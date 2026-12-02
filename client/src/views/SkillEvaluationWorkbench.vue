<template>
  <MainLayout :show-project-switcher="false">
    <main class="skill-workbench" aria-labelledby="workbench-title">
      <header class="workbench-header">
        <div><div class="eyebrow">QUALITY / SKILLS</div><h1 id="workbench-title">Skill 测评工作台</h1><p>发布前验收与版本回归 · 真实执行、独立验证、证据可追溯</p></div>
        <div class="project-controls"><el-select :model-value="projectId" :loading="projectsLoading" clearable filterable placeholder="请选择项目" aria-label="测评所属项目" data-project-select @update:model-value="changeProject"><el-option v-for="project in projects" :key="project.id" :label="project.name" :value="String(project.id)" /></el-select><el-button :disabled="!projectId" :loading="loading" @click="refresh">刷新</el-button></div>
      </header>
      <el-alert v-if="projectsError" :title="projectsError" type="error" :closable="false" show-icon><template #default><el-button link @click="loadProjects">重试加载项目</el-button></template></el-alert>
      <el-alert v-if="actionError" :title="actionError" type="error" :closable="false" show-icon data-action-error />
      <el-empty v-if="!projectId && !projectsLoading" :description="route.query.project_id ? '项目不存在或无访问权限，请重新选择项目' : '先选择项目，查看团队共享的 Skill 资产与测评记录'" :image-size="100" />
      <section v-if="projectId && accessDenied" class="access-notice" data-access-denied>
        <el-alert title="缺少此项目的 Skill 测评访问权限" type="warning" :closable="false" show-icon>
          <p>请联系项目负责人或平台管理员检查你的项目角色。若这是刚升级的环境，还需检查 Skill 测评权限是否已初始化。</p>
          <p>授权后可重新检查，也可以在上方选择其他项目。</p>
          <el-button :loading="loading" @click="refresh" data-recheck-access>重新检查权限</el-button>
          <el-button link @click="changeProject('')" data-change-project>选择其他项目</el-button>
        </el-alert>
      </section>
      <template v-if="projectId && !accessDenied">
        <el-alert v-if="loadErrors.length" title="部分数据暂时不可用" type="error" :closable="false" show-icon data-load-errors><ul class="error-list"><li v-for="item in loadErrors" :key="item.key">{{ item.label }}：{{ item.message }}</li></ul></el-alert>
        <template v-if="route.params.evaluationId">
          <RunDetail v-if="selectedRun" :key="`${projectId}-${selectedRun.id}`" :project-id="projectId" :run="selectedRun" :refreshing="detailLoading" @back="backToWorkbench" @refresh="loadRunDetail" @updated="updateRun" />
          <div v-else v-loading="detailLoading" class="detail-placeholder"><el-button link @click="backToWorkbench">← 返回工作台</el-button><el-empty :description="detailError || (detailLoading ? '正在加载运行证据…' : '运行详情不可用')" /><el-button v-if="detailError" @click="loadRunDetail">重试</el-button></div>
        </template>
        <template v-else>
          <div class="overview-grid"><article v-for="stat in stats" :key="stat.label"><span>{{ stat.label }}</span><strong>{{ stat.value }}</strong><small>{{ stat.description }}</small></article></div>
          <el-alert v-if="!errors.runtimes && !loading && !runtimes.some(runtime => runtime.available)" title="真实运行器尚未就绪" description="可以登记 Skill、维护用例集和检查执行条件。只有服务端确认运行组合可用后才能开始真实执行；未执行的任务不会产生通过报告。" type="warning" :closable="false" show-icon />
          <el-tabs v-model="activeTab" class="workbench-tabs">
            <el-tab-pane label="Skill 资产" name="skills">
              <div class="panel-toolbar"><div><h2>项目 Skill</h2><p>每次上传或 Git 登记生成独立版本，已用于运行的内容不会被覆盖。</p></div><el-button type="primary" :disabled="!can('write')" @click="openAssetDialog">登记 Skill</el-button></div>
              <el-table v-loading="loading" :data="skills" row-key="id">
                <el-table-column label="Skill" min-width="200"><template #default="{row}"><strong>{{ row.name }}</strong><p class="row-description">{{ row.description || '暂无描述' }}</p></template></el-table-column>
                <el-table-column label="最新版本" min-width="130"><template #default="{row}">{{ row.latestVersion?.version || row.latestVersion?.id || '尚无版本' }}</template></el-table-column>
                <el-table-column label="内容摘要" min-width="190"><template #default="{row}"><code>{{ row.latestVersion?.digest?.slice(0, 20) || '—' }}</code></template></el-table-column>
                <el-table-column label="创建时间" min-width="170"><template #default="{row}">{{ dateText(row.createdAt) }}</template></el-table-column>
                <el-table-column label="操作" width="190"><template #default="{row}"><el-button link type="primary" @click="showVersions(row)">版本</el-button><el-button link type="primary" :disabled="!can('write')" @click="openVersionDialog(row)">新增版本</el-button></template></el-table-column>
                <template #empty><el-empty :description="errors.skills ? '资产数据加载失败，请刷新重试' : '尚无 Skill，登记资产后上传首个版本'" :image-size="70" /></template>
              </el-table>
            </el-tab-pane>
            <el-tab-pane label="用例集" name="suites">
              <div class="panel-toolbar"><div><h2>用例与验收标准</h2><p>发布后冻结版本；正式验收要求独立审核，接口会校验审核权限。</p></div><el-button type="primary" :disabled="!can('write')" @click="editSuite(null)">新建用例集</el-button></div>
              <el-table :data="suites" row-key="id"><el-table-column prop="name" label="名称" min-width="200" /><el-table-column label="修订" width="90"><template #default="{row}">r{{ row.revision }}</template></el-table-column><el-table-column label="用例" width="90"><template #default="{row}">{{ row.cases?.length ?? row.caseCount ?? '—' }}</template></el-table-column><el-table-column label="状态" width="120"><template #default="{row}"><el-tag :type="row.status === 'published' ? 'success' : 'info'">{{ labelOf(row.status) }}</el-tag><p class="row-description">判定器：{{ row.validation?.status === 'passed' ? '验证通过' : row.validation?.status === 'failed' ? '验证失败' : '未验证' }}</p></template></el-table-column><el-table-column label="操作" min-width="270"><template #default="{row}"><el-button link type="primary" :disabled="!can('write')" @click="editSuite(row)">{{ row.status === 'published' ? '复制为新草稿' : '编辑' }}</el-button><el-button v-if="row.status === 'draft'" link type="primary" :disabled="!can('write')" @click="validationSuite = row">验证判定器</el-button><el-button v-if="row.status === 'draft'" link type="primary" :loading="publishingId === row.id" :disabled="!can('review') || row.validation?.status !== 'passed'" @click="publishSuite(row)">审核发布</el-button></template></el-table-column><template #empty><el-empty :description="errors.suites ? '用例集暂时不可用' : '创建包含真实任务和独立断言的用例集'" :image-size="70" /></template></el-table>
            </el-tab-pane>
            <el-tab-pane label="测评计划" name="plans">
              <div class="panel-toolbar"><div><h2>冻结配置后执行</h2><p>配置变化会使预检失效；创建与执行由服务端再次校验。</p></div><el-button type="primary" :disabled="!can('execute') || !!errors.skills || !!errors.suites || !!errors.runtimes" @click="openPlanDialog()" data-new-plan>新建计划</el-button></div>
              <el-table :data="plans" row-key="id"><el-table-column prop="name" label="计划" min-width="220" /><el-table-column label="用途" width="150"><template #default="{row}">{{ purposeLabel(row.purpose) }}</template></el-table-column><el-table-column label="重复次数" width="100"><template #default="{row}">{{ row.repeats ?? '—' }}</template></el-table-column><el-table-column label="创建时间" min-width="170"><template #default="{row}">{{ dateText(row.createdAt) }}</template></el-table-column><el-table-column label="操作" width="200"><template #default="{row}"><el-button link type="primary" :disabled="!can('execute')" @click="prepareExistingPlan(row)">预检并执行</el-button><el-button link @click="openPlanDialog(row)">复制配置</el-button></template></el-table-column><template #empty><el-empty :description="errors.plans ? '计划暂时不可用' : '尚无计划，先准备 Skill 版本与用例集'" :image-size="70" /></template></el-table>
            </el-tab-pane>
            <el-tab-pane label="运行记录" name="runs">
              <div class="panel-toolbar"><div><h2>运行与发布结论</h2><p>生命周期结束不等于业务通过，基础设施异常单独标识。</p></div><el-button @click="refreshRuns">刷新运行</el-button></div>
              <el-table :data="runs" row-key="id"><el-table-column label="运行" min-width="220"><template #default="{row}"><el-button type="primary" link @click="viewRun(row)">{{ row.name || row.planName || `运行 ${row.id}` }}</el-button><p class="row-description">{{ row.id }}</p></template></el-table-column><el-table-column label="执行状态" width="130"><template #default="{row}"><el-tag :type="statusTone(row.status)">{{ labelOf(row.status) }}</el-tag></template></el-table-column><el-table-column label="发布门禁" width="140"><template #default="{row}"><el-tag :type="statusTone(row.gate?.status)">{{ labelOf(row.gate?.status || 'not_evaluated') }}</el-tag></template></el-table-column><el-table-column label="创建时间" min-width="170"><template #default="{row}">{{ dateText(row.createdAt) }}</template></el-table-column><el-table-column label="操作" width="110"><template #default="{row}"><el-button link type="primary" @click="viewRun(row)">查看证据</el-button></template></el-table-column><template #empty><el-empty :description="errors.runs ? '运行数据暂时不可用' : '暂无运行记录，不展示模拟结果'" :image-size="70" /></template></el-table>
            </el-tab-pane>
            <el-tab-pane label="运行能力" name="runtimes">
              <div class="panel-toolbar"><div><h2>运行组合与认证范围</h2><p>可用性与生产认证分别显示，实际执行范围由预检确认。</p></div></div>
              <div class="runtime-grid"><article v-for="runtime in runtimes" :key="runtime.id" class="runtime-card"><div class="runtime-heading"><h3>{{ runtime.name || runtime.id }}</h3><el-tag :type="runtime.available ? 'success' : 'warning'">{{ runtime.available ? '可用' : '未就绪' }}</el-tag></div><p>{{ runtime.unavailableReason || runtime.reason || (runtime.available ? '可提交预检验证当前任务的执行条件' : '服务未提供可执行的认证组合') }}</p><el-tag :type="runtime.releaseCertified ? 'success' : 'info'" size="small">{{ runtime.releaseCertified ? '已完成生产认证' : '尚未完成生产认证' }}</el-tag><p v-if="!runtime.releaseCertified" class="helper">仅限已开放的开发试跑，正式发布会被阻断。</p><details><summary>查看能力与限制</summary><pre>{{ jsonText(runtime.capabilities || {}) }}</pre></details></article></div><el-empty v-if="!runtimes.length" :description="errors.runtimes ? '运行能力服务暂时不可用' : '尚未登记运行组合，请联系平台管理员'" :image-size="70" />
            </el-tab-pane>
          </el-tabs>
          <div v-if="['skills', 'suites', 'plans', 'runs'].includes(activeTab)" class="list-footer"><span>已加载 {{ destinations[activeTab].value.length }} / {{ totals[activeTab] ?? '—' }} 条</span><el-button v-if="(totals[activeTab] || 0) > destinations[activeTab].value.length" :loading="loadingMore" @click="loadMore">加载更多</el-button></div>
        </template>
      </template>
    </main>

    <el-dialog v-if="projectId" v-model="assetDialog" title="登记 Skill" width="560px" :close-on-click-modal="false">
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" class="space" />
      <el-form label-position="top" :disabled="mutating"><el-form-item label="名称"><el-input v-model="assetForm.name" maxlength="120" placeholder="例如：内部文档导出" /></el-form-item><el-form-item label="描述"><el-input v-model="assetForm.description" type="textarea" :rows="3" placeholder="说明业务能力和适用范围" /></el-form-item><el-form-item label="调用方式"><el-checkbox-group v-model="assetForm.invocationModes"><el-checkbox value="explicit">显式调用</el-checkbox><el-checkbox value="natural">自然选用</el-checkbox></el-checkbox-group></el-form-item></el-form>
      <template #footer><el-button @click="assetDialog = false">取消</el-button><el-button type="primary" :loading="mutating" @click="saveAsset">登记并添加版本</el-button></template>
    </el-dialog>
    <el-dialog v-if="projectId" v-model="versionDialog" :title="`新增版本 · ${versionSkill?.name || ''}`" width="660px" :close-on-click-modal="false">
      <el-alert v-if="dialogError" :title="dialogError" type="error" :closable="false" class="space" />
      <el-form label-position="top" :disabled="mutating"><el-form-item label="来源"><el-radio-group v-model="versionForm.sourceType"><el-radio-button value="upload">上传压缩包</el-radio-button><el-radio-button value="git">Git 精确提交</el-radio-button></el-radio-group></el-form-item><template v-if="versionForm.sourceType === 'upload'"><el-form-item label="Skill 压缩包"><input ref="fileInput" type="file" accept=".zip" :disabled="mutating" aria-label="Skill 压缩包" @change="selectVersionFile" /></el-form-item><p class="helper">仅支持 .zip<span v-if="versionLimits">，最大 {{ formatFileSize(versionLimits.maxBytes) }}</span>。支持根目录含 SKILL.md 的 Skill 包，也支持“一个 Skill ZIP + 同级安装包”的交付包，安装包会一并保留。上传不代表通过执行验收。</p></template><template v-else><el-form-item label="HTTPS 仓库地址"><el-input v-model="versionForm.url" placeholder="https://github.com/organization/repository.git" /></el-form-item><el-form-item label="Commit（40 位摘要）"><el-input v-model="versionForm.commit" maxlength="40" placeholder="使用确定提交，避免运行时分支变化" /></el-form-item><el-form-item label="Skill 子目录"><el-input v-model="versionForm.subdir" placeholder="例如 skills/my-skill，根目录可留空" /></el-form-item><p class="helper">私有仓库由服务端受控连接器访问。请勿将账号、Token 或密码放入 URL。</p></template></el-form>
      <el-progress v-if="mutating && versionForm.sourceType === 'upload'" :percentage="versionProgress" /><p v-if="versionUploadedFile" class="helper">文件已上传，登记失败后可直接重试。</p>
      <template #footer><el-button @click="closeVersionDialog">{{ mutating ? '取消操作' : '取消' }}</el-button><el-button type="primary" :loading="mutating" @click="saveVersion">登记版本</el-button></template>
    </el-dialog>
    <el-drawer v-if="projectId" v-model="versionsDrawer" :title="`${versionSkill?.name || ''} · 版本记录`" size="min(760px, 95vw)"><el-alert v-if="versionsError" :title="versionsError" type="error" :closable="false" /><div v-loading="versionsLoading"><el-empty v-if="!versionsLoading && !versions.length" description="尚无版本" /><article v-for="version in versions" :key="version.id" class="version-card"><div><strong>{{ version.version || version.id }}</strong><el-tag size="small" type="info">{{ version.sourceType || '来源未提供' }}</el-tag></div><p>内容摘要</p><code>{{ version.digest || '未提供' }}</code><p>{{ dateText(version.createdAt) }}</p><div class="version-review"><el-tag :type="version.precheck?.sourceReviewed ? 'success' : 'warning'" size="small">{{ version.precheck?.sourceReviewed ? '来源已审核' : '正式验收前需来源审核' }}</el-tag><el-button v-if="!version.precheck?.sourceReviewed" link type="primary" :loading="reviewingVersionId === version.id" :disabled="!can('review')" @click="reviewVersion(version)">审核来源</el-button></div><details><summary>来源与结构检查</summary><pre>{{ jsonText({ sourceRef: version.sourceRef, sourceCommit: version.sourceCommit, precheck: version.precheck }) }}</pre></details></article><el-button v-if="versionsTotal > versions.length" :loading="versionsLoading" @click="showVersions(versionSkill, true)">加载更早版本（已加载 {{ versions.length }} / {{ versionsTotal }}）</el-button></div></el-drawer>
    <SuiteEditor v-if="projectId && suiteDialog" :key="`${projectId}-suite`" :project-id="projectId" :suite="editingSuite" @close="suiteDialog = false" @saved="suiteSaved" />
    <ValidatorCheck v-if="projectId && validationSuite" :key="`${projectId}-${validationSuite.id}`" :project-id="projectId" :suite="validationSuite" @close="validationSuite = null" @validated="validationSaved" />
    <PlanComposer v-if="projectId && planDialog" :key="`${projectId}-plan`" :project-id="projectId" :skills="skills" :suites="suites" :runtimes="runtimes" :initial-plan="editingPlan" @close="planDialog = false" @saved="planSaved" @started="runStarted" />
    <el-dialog v-if="projectId" v-model="executionDialog" title="执行已冻结计划" width="680px" :close-on-click-modal="false"><el-alert v-if="executionError" :title="executionError" type="error" :closable="false" class="space" /><p>{{ executionPlan?.name }}</p><el-alert v-if="executionCheck" :title="executionCheck.ready ? '当前执行条件已通过预检' : '当前执行条件未满足'" :type="executionCheck.ready ? 'success' : 'warning'" :closable="false" /><ul class="checks"><li v-for="(check,index) in executionCheck?.checks || executionCheck?.issues || []" :key="index">{{ check.message }} <code>{{ check.code }}</code></li></ul><p class="helper">服务端按冻结版本执行。若执行请求响应中断，重试沿用同一请求标识，避免重复创建运行。</p><template #footer><el-button @click="executionDialog = false">关闭</el-button><el-button :loading="executionBusy === 'check'" :disabled="!!executionBusy" @click="checkExistingPlan">重新预检</el-button><el-button type="primary" :disabled="executionCheck?.ready !== true || !!executionBusy" :loading="executionBusy === 'run'" @click="executeExistingPlan">开始真实执行</el-button></template></el-dialog>
  </MainLayout>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import MainLayout from '../components/MainLayout.vue'
import SuiteEditor from '../components/skill-evaluation/SuiteEditor.vue'
import PlanComposer from '../components/skill-evaluation/PlanComposer.vue'
import RunDetail from '../components/skill-evaluation/RunDetail.vue'
import ValidatorCheck from '../components/skill-evaluation/ValidatorCheck.vue'
import { getProjects } from '../api/project'
import { useFileUpload } from '../composables/useFileUpload'
import { formatFileSize, isFileCanceled } from '../utils/files'
import { getFilePolicy } from '../api/files'
import { createSkill, createSkillVersion, getSkillOverview, getSkillPlans, getSkillRun, getSkillRuns, getSkillRuntimes, getSkills, getSkillSuites, getSkillVersions, preflightSkillPlan, publishSkillSuite, reviewSkillVersion, startSkillRun } from '../api/skillEvaluation'
import { dateText, failureText, isRunActive, jsonText, labelOf, listData, newRequestKey, statusTone } from '../utils/skillEvaluation'

const route = useRoute(); const router = useRouter()
const projects = ref([]); const projectsLoading = ref(false); const projectsError = ref('')
const projectId = computed(() => { const value = String(route.query.project_id || ''); return projects.value.some(project => String(project.id) === value) ? value : '' })
const skills = ref([]); const suites = ref([]); const plans = ref([]); const runs = ref([]); const runtimes = ref([]); const overview = ref(null)
const totals = reactive({}); const pages = reactive({}); const loadingMore = ref(false)
const loading = ref(false); const activeTab = ref('skills'); const actionError = ref(''); const errors = reactive({})
const accessDenied = ref(false)
const labels = { skills: 'Skill 资产', suites: '用例集', plans: '计划', runs: '运行记录', runtimes: '运行能力', overview: '项目概览' }
const loadErrors = computed(() => Object.entries(errors).filter(([,message]) => message).map(([key,message]) => ({ key, label: labels[key], message })))
const can = permission => overview.value?.permissions?.[permission] === true
const stats = computed(() => [
  { label: 'Skill 资产', value: errors.skills ? '—' : (overview.value?.skills ?? totals.skills ?? skills.value.length), description: '项目共享的业务能力' },
  { label: '用例集', value: errors.suites ? '—' : (overview.value?.suites ?? totals.suites ?? suites.value.length), description: '草稿与已发布验收标准' },
  { label: '测评计划', value: errors.plans ? '—' : (overview.value?.plans ?? totals.plans ?? plans.value.length), description: '版本与运行组合的快照' },
  { label: '进行中的运行', value: errors.runs ? '—' : (overview.value?.activeRuns ?? runs.value.filter(isRunActive).length), description: '包含执行、评分与清理' },
])
let disposed = false; let generation = 0; let runsGeneration = 0; let controller; let pollTimer; let detailGeneration = 0; let detailController; let versionsGeneration = 0
const selectedRun = ref(null); const detailLoading = ref(false); const detailError = ref('')
const assetDialog = ref(false); const assetForm = reactive({ name: '', description: '', invocationModes: ['explicit'] })
const versionDialog = ref(false); const versionSkill = ref(null); const fileInput = ref(null)
const versionLimits = ref(null)
const versionTransfer = useFileUpload('skill_package', () => projectId.value, () => ({ ...versionLimits.value, extensions: ['zip'] }))
const { progress: versionProgress, uploadedFile: versionUploadedFile } = versionTransfer
let versionController; let versionPolicyController; let versionRevision = 0
const versionForm = reactive({ sourceType: 'upload', url: '', commit: '', subdir: '' })
const dialogError = ref(''); const mutating = ref(false); const versionsDrawer = ref(false); const versions = ref([]); const versionsTotal = ref(0); let versionsPage = 1; const versionsLoading = ref(false); const versionsError = ref('')
const reviewingVersionId = ref(null)
const validationSuite = ref(null)
const suiteDialog = ref(false); const editingSuite = ref(null); const publishingId = ref(null)
const planDialog = ref(false); const editingPlan = ref(null)
const executionDialog = ref(false); const executionPlan = ref(null); const executionCheck = ref(null); const executionError = ref(''); const executionBusy = ref(''); const executionKey = ref('')

async function loadProjects() {
  projectsLoading.value = true; projectsError.value = ''
  try { const response = await getProjects(); if (!disposed) projects.value = listData(response) }
  catch (reason) { if (!disposed) projectsError.value = failureText(reason, '加载项目失败') }
  finally { if (!disposed) projectsLoading.value = false }
}
function changeProject(value) { router.push({ name: 'SkillEvaluation', query: value ? { project_id: value } : {} }) }
function resetProjectState() {
  cancelVersionOperation(); versionTransfer.select(null)
  generation++; runsGeneration++; detailGeneration++; versionsGeneration++; controller?.abort(); detailController?.abort(); window.clearTimeout(pollTimer)
  skills.value = []; suites.value = []; plans.value = []; runs.value = []; runtimes.value = []; overview.value = null; selectedRun.value = null; versions.value = []
  for (const key of Object.keys(errors)) delete errors[key]
  for (const key of Object.keys(totals)) delete totals[key]
  for (const key of Object.keys(pages)) delete pages[key]
  loadingMore.value = false; reviewingVersionId.value = null
  actionError.value = ''; detailError.value = ''; detailLoading.value = false; loading.value = false
  accessDenied.value = false
  assetDialog.value = false; versionDialog.value = false; versionsDrawer.value = false; suiteDialog.value = false; planDialog.value = false; executionDialog.value = false; validationSuite.value = null
  mutating.value = false; publishingId.value = null; executionBusy.value = ''; executionCheck.value = null; executionPlan.value = null; versionSkill.value = null
}
function isProjectAccessDenied(reason) {
  return reason?.response?.data?.reasonCode === 'PROJECT_PERMISSION_DENIED' || reason?.response?.status === 403
}
function denyProjectAccess() {
  resetProjectState()
  accessDenied.value = true
}
const destinations = { skills, suites, plans, runs, runtimes, overview }
async function loadWorkspace() {
  if (!projectId.value || disposed) return
  const pid = projectId.value; const ticket = ++generation
  controller?.abort(); controller = new AbortController(); loading.value = true
  // Check project access once before fanning out to protected resources.
  // Other overview failures still permit independent sections to load.
  try {
    const response = await getSkillOverview(pid, controller.signal)
    if (disposed || ticket !== generation || pid !== projectId.value) return
    if (response.data?.permissions?.read === false) { denyProjectAccess(); return }
    overview.value = response.data; delete errors.overview; accessDenied.value = false
  } catch (reason) {
    if (disposed || ticket !== generation || pid !== projectId.value) return
    if (isProjectAccessDenied(reason)) { denyProjectAccess(); return }
    if (reason?.code === 'ERR_CANCELED') return
    overview.value = null; errors.overview = failureText(reason)
  }
  const requests = { skills: getSkills, suites: getSkillSuites, plans: getSkillPlans, runs: getSkillRuns, runtimes: getSkillRuntimes }
  const entries = Object.entries(requests)
  const results = await Promise.allSettled(entries.map(([,fetch]) => fetch(pid, controller.signal)))
  if (disposed || ticket !== generation || pid !== projectId.value) return
  if (results.some(result => result.status === 'rejected' && isProjectAccessDenied(result.reason))) { denyProjectAccess(); return }
  accessDenied.value = false
  results.forEach((result,index) => { const key = entries[index][0]; if (result.status === 'fulfilled') { destinations[key].value = key === 'overview' ? result.value.data : listData(result.value); totals[key] = result.value.total ?? listData(result.value).length; pages[key] = 1; delete errors[key] } else if (result.reason?.code !== 'ERR_CANCELED') { destinations[key].value = key === 'overview' ? null : []; errors[key] = failureText(result.reason) } })
  loading.value = false; schedulePoll()
  if (route.params.evaluationId) loadRunDetail()
}
async function loadMore() {
  const key = activeTab.value
  const requests = { skills: getSkills, suites: getSkillSuites, plans: getSkillPlans, runs: getSkillRuns }
  if (loadingMore.value || !requests[key] || !projectId.value || accessDenied.value) return
  const pid = projectId.value; const ticket = generation; const page = (pages[key] || 1) + 1
  loadingMore.value = true
  try {
    const response = await requests[key](pid, undefined, { page, page_size: 30 })
    if (disposed || ticket !== generation || pid !== projectId.value) return
    const next = listData(response)
    destinations[key].value = [...destinations[key].value, ...next.filter(item => !destinations[key].value.some(existing => existing.id === item.id))]
    totals[key] = response.total ?? destinations[key].value.length; pages[key] = page; delete errors[key]
  } catch (reason) { if (!disposed && ticket === generation && pid === projectId.value) { if (isProjectAccessDenied(reason)) denyProjectAccess(); else errors[key] = failureText(reason) } }
  finally { if (!disposed && ticket === generation) loadingMore.value = false }
}
function schedulePoll() {
  window.clearTimeout(pollTimer)
  if (!disposed && !accessDenied.value && projectId.value && (route.params.evaluationId ? isRunActive(selectedRun.value) : runs.value.some(isRunActive))) pollTimer = window.setTimeout(async () => { if (!document.hidden) { if (route.params.evaluationId) await loadRunDetail(); else await refreshRuns() } schedulePoll() }, 5000)
}
async function refreshRuns() {
  if (!projectId.value || disposed || accessDenied.value) return
  const pid = projectId.value; const ticket = generation; const runTicket = ++runsGeneration
  try { const response = await getSkillRuns(pid); if (!disposed && ticket === generation && runTicket === runsGeneration && pid === projectId.value) { const fresh = listData(response); runs.value = [...fresh, ...runs.value.filter(run => !fresh.some(item => item.id === run.id))]; totals.runs = response.total ?? runs.value.length; delete errors.runs; schedulePoll() } }
  catch (reason) { if (!disposed && ticket === generation && runTicket === runsGeneration && pid === projectId.value) { if (isProjectAccessDenied(reason)) denyProjectAccess(); else errors.runs = failureText(reason) } }
}
async function loadRunDetail() {
  const id = route.params.evaluationId; const pid = projectId.value
  if (!id || !pid || disposed || accessDenied.value) return
  const ticket = ++detailGeneration; detailController?.abort(); detailController = new AbortController(); detailLoading.value = true; detailError.value = ''
  try { const response = await getSkillRun(pid, id, detailController.signal); if (!disposed && ticket === detailGeneration && pid === projectId.value) { selectedRun.value = response.data; schedulePoll() } }
  catch (reason) { if (!disposed && ticket === detailGeneration && reason.code !== 'ERR_CANCELED') { if (isProjectAccessDenied(reason)) denyProjectAccess(); else { detailError.value = failureText(reason); selectedRun.value = null } } }
  finally { if (!disposed && ticket === detailGeneration) detailLoading.value = false }
}
function refresh() { loadWorkspace() }
function viewRun(run) { router.push({ name: 'SkillEvaluationDetail', params: { evaluationId: run.id }, query: { project_id: projectId.value } }) }
function backToWorkbench() { activeTab.value = 'runs'; router.push({ name: 'SkillEvaluation', query: { project_id: projectId.value } }) }
function updateRun(run) { if (run?.id === selectedRun.value?.id) selectedRun.value = { ...selectedRun.value, ...run } }
function purposeLabel(purpose) { return ({ development: '开发试跑', first_release: '首次发布验收', regression: '版本回归验收' })[purpose] || purpose || '—' }

watch(projectId, () => { resetProjectState(); if (projectId.value) loadWorkspace() }, { immediate: true, flush: 'sync' })
watch(() => route.params.evaluationId, () => { detailGeneration++; detailController?.abort(); selectedRun.value = null; detailError.value = ''; if (loading.value) return; if (route.params.evaluationId) loadRunDetail(); else refreshRuns() })

function openAssetDialog() { Object.assign(assetForm, { name: '', description: '', invocationModes: ['explicit'] }); dialogError.value = ''; assetDialog.value = true }
async function saveAsset() {
  if (mutating.value || !projectId.value) return
  dialogError.value = ''
  if (!assetForm.name.trim() || !assetForm.invocationModes.length) { dialogError.value = '请填写名称并选择至少一种调用方式'; return }
  const pid = projectId.value; const ticket = generation; mutating.value = true
  try { const response = await createSkill(pid, { ...assetForm, name: assetForm.name.trim() }); if (disposed || pid !== projectId.value || ticket !== generation) return; assetDialog.value = false; ElMessage.success('Skill 已登记'); openVersionDialog(response.data); loadWorkspace() }
  catch (reason) { if (!disposed && pid === projectId.value && ticket === generation) dialogError.value = failureText(reason) }
  finally { if (!disposed && pid === projectId.value) mutating.value = false }
}
function cancelVersionOperation() { versionRevision++; versionController?.abort(); versionPolicyController?.abort(); mutating.value = false }
function closeVersionDialog() { cancelVersionOperation(); versionDialog.value = false }
function selectVersionFile(event) { cancelVersionOperation(); versionTransfer.select(event.target.files?.[0]); dialogError.value = '' }
function resetVersionFile() { cancelVersionOperation(); versionTransfer.select(null); if (fileInput.value) fileInput.value.value = '' }
watch(() => versionForm.sourceType, resetVersionFile, { flush: 'sync' })
watch(versionDialog, visible => { if (!visible) cancelVersionOperation() }, { flush: 'sync' })
async function openVersionDialog(skill) {
  resetVersionFile(); versionLimits.value = null; versionSkill.value = skill; Object.assign(versionForm, { sourceType: 'upload', url: '', commit: '', subdir: '' }); dialogError.value = ''; versionDialog.value = true
  const pid = projectId.value; const revision = versionRevision; const controller = new AbortController(); versionPolicyController = controller
  try { const response = await getFilePolicy(pid, controller.signal); if (!disposed && pid === projectId.value && revision === versionRevision && !controller.signal.aborted) versionLimits.value = response.data?.purposes?.skill_package || null }
  catch (reason) { if (!disposed && pid === projectId.value && revision === versionRevision && !isFileCanceled(reason)) dialogError.value = failureText(reason, '加载上传策略失败，可重新登记重试') }
}
async function saveVersion() {
  if (mutating.value || !versionSkill.value || !projectId.value) return
  const pid = projectId.value; const ticket = generation; const revision = ++versionRevision; const skillId = versionSkill.value.id
  versionController = new AbortController(); const signal = versionController.signal; dialogError.value = ''; mutating.value = true
  const current = () => !disposed && pid === projectId.value && ticket === generation && revision === versionRevision && !signal.aborted
  try {
    let data
    if (versionForm.sourceType === 'upload') {
      if (!versionLimits.value) {
        const response = await getFilePolicy(pid, signal)
        if (!current()) return
        versionLimits.value = response.data?.purposes?.skill_package || null
        if (!versionLimits.value) throw new Error('Skill 上传策略不可用，请联系管理员')
      }
      const file = await versionTransfer.ensureUploaded(signal)
      if (!current()) return
      data = { fileId: file.id }
    } else {
      let url; try { url = new URL(versionForm.url) } catch { throw new Error('请输入合法 HTTPS 仓库地址') }
      if (url.protocol !== 'https:' || url.username || url.password) throw new Error('只允许不含凭证的 HTTPS 仓库地址')
      if (!/^[a-fA-F0-9]{40}$/.test(versionForm.commit)) throw new Error('请填写完整的 40 位 Commit 摘要')
      data = { source: { type: 'git', url: versionForm.url.trim(), commit: versionForm.commit, subdir: versionForm.subdir.trim() } }
    }
    await createSkillVersion(pid, skillId, data, signal)
    if (!current()) return
    versionTransfer.select(null); versionDialog.value = false; ElMessage.success('版本已登记，尚未执行测评'); await loadWorkspace()
  } catch (reason) { if (current() && !isFileCanceled(reason)) dialogError.value = failureText(reason) }
  finally { if (current()) mutating.value = false }
}
async function showVersions(skill, append = false) {
  if (append && versionsLoading.value) return
  versionSkill.value = skill; versionsDrawer.value = true; if (!append) { versions.value = []; versionsTotal.value = 0; versionsPage = 1 }
  versionsError.value = ''; versionsLoading.value = true
  const nextPage = append ? versionsPage + 1 : 1
  const ticket = ++versionsGeneration; const pid = projectId.value
  try { const response = await getSkillVersions(pid, skill.id, undefined, { page: nextPage, page_size: 30 }); if (!disposed && ticket === versionsGeneration && pid === projectId.value) { const next = listData(response); versions.value = append ? [...versions.value, ...next.filter(item => !versions.value.some(existing => existing.id === item.id))] : next; versionsTotal.value = response.total ?? versions.value.length; versionsPage = nextPage } }
  catch (reason) { if (!disposed && ticket === versionsGeneration && pid === projectId.value) versionsError.value = failureText(reason) }
  finally { if (!disposed && ticket === versionsGeneration) versionsLoading.value = false }
}
async function reviewVersion(version) {
  if (reviewingVersionId.value) return
  const pid = projectId.value; const ticket = generation; reviewingVersionId.value = version.id; versionsError.value = ''
  try {
    const { value } = await ElMessageBox.prompt('请确认来源、脚本及依赖已审核，填写审核说明。服务端会校验独立审核权限。', '版本来源审核', { confirmButtonText: '确认审核', cancelButtonText: '取消', inputValidator: value => (value?.trim().length >= 3) || '审核说明至少 3 个字符' })
    if (disposed || pid !== projectId.value || ticket !== generation) return
    const response = await reviewSkillVersion(pid, version.id, value)
    if (disposed || pid !== projectId.value || ticket !== generation) return
    const index = versions.value.findIndex(item => item.id === version.id)
    if (index >= 0) versions.value[index] = response.data
    ElMessage.success('来源审核已记录')
    loadWorkspace()
  } catch (reason) { if (!disposed && pid === projectId.value && ticket === generation && reason !== 'cancel' && reason !== 'close') versionsError.value = failureText(reason) }
  finally { if (!disposed && pid === projectId.value) reviewingVersionId.value = null }
}
function editSuite(suite) { editingSuite.value = suite; suiteDialog.value = true }
function validationSaved(suite) { const index = suites.value.findIndex(item => item.id === suite.id); if (index >= 0) suites.value[index] = suite }
function suiteSaved() { suiteDialog.value = false; ElMessage.success('用例集草稿已保存'); loadWorkspace() }
async function publishSuite(suite) {
  if (publishingId.value) return
  const pid = projectId.value; const ticket = generation; publishingId.value = suite.id; actionError.value = ''
  try {
    const { value } = await ElMessageBox.prompt('确认用例覆盖与判定器已审核，并填写审核说明。服务端会校验独立审核与项目权限。', '发布用例集', { confirmButtonText: '审核并发布', cancelButtonText: '取消', inputPlaceholder: '审核结论与覆盖范围', inputValidator: value => (value?.trim().length >= 3) || '审核说明至少 3 个字符' })
    if (disposed || pid !== projectId.value || ticket !== generation) return
    await publishSkillSuite(pid, suite.id, { revision: suite.revision, reviewNote: value })
    if (disposed || pid !== projectId.value || ticket !== generation) return
    ElMessage.success('用例集已发布'); loadWorkspace()
  } catch (reason) { if (!disposed && pid === projectId.value && ticket === generation && reason !== 'cancel' && reason !== 'close') actionError.value = failureText(reason) }
  finally { if (!disposed && pid === projectId.value) publishingId.value = null }
}
function openPlanDialog(plan = null) { editingPlan.value = plan; planDialog.value = true }
function planSaved() { planDialog.value = false; activeTab.value = 'plans'; ElMessage.success('计划已创建'); loadWorkspace() }
function runStarted(run) { planDialog.value = false; executionDialog.value = false; ElMessage.success('服务端已接受执行请求'); viewRun(run); loadWorkspace() }
function existingPlanPayload() {
  const plan = executionPlan.value
  return Object.fromEntries(['name', 'purpose', 'skillVersionId', 'baselineVersionId', 'suiteId', 'runtimeId', 'repeats', 'includeWithoutSkill', 'scope', 'budget', 'gatePolicy'].filter(key => plan[key] != null).map(key => [key, plan[key]]))
}
function prepareExistingPlan(plan) { executionPlan.value = plan; executionCheck.value = null; executionError.value = ''; executionKey.value = newRequestKey(); executionDialog.value = true; checkExistingPlan() }
async function checkExistingPlan() {
  if (!executionPlan.value || executionBusy.value) return
  const pid = projectId.value; const ticket = generation; executionBusy.value = 'check'; executionError.value = ''; executionCheck.value = null
  try { const response = await preflightSkillPlan(pid, existingPlanPayload()); if (!disposed && pid === projectId.value && ticket === generation) executionCheck.value = response.data }
  catch (reason) { if (!disposed && pid === projectId.value && ticket === generation) executionError.value = failureText(reason) }
  finally { if (!disposed && pid === projectId.value) executionBusy.value = '' }
}
async function executeExistingPlan() {
  if (executionBusy.value || executionCheck.value?.ready !== true || !executionPlan.value) return
  const pid = projectId.value; const ticket = generation; executionBusy.value = 'run'; executionError.value = ''
  try { const response = await startSkillRun(pid, executionPlan.value.id, executionKey.value); if (!disposed && pid === projectId.value && ticket === generation) runStarted(response.data) }
  catch (reason) { if (!disposed && pid === projectId.value && ticket === generation) executionError.value = failureText(reason) }
  finally { if (!disposed && pid === projectId.value) executionBusy.value = '' }
}
onMounted(loadProjects)
onBeforeUnmount(() => { disposed = true; resetProjectState() })
defineExpose({ openVersionDialog, projectId, skills, suites, plans, runs, loadWorkspace, changeProject, prepareExistingPlan, executeExistingPlan })
</script>

<style scoped>
.skill-workbench { flex: 1; overflow-y: auto; min-width: 0; padding: 28px 32px 48px; display: flex; flex-direction: column; gap: 22px; color: var(--el-text-color-primary); }.workbench-header { display: flex; align-items: center; justify-content: space-between; gap: 24px; }.eyebrow { color: var(--el-color-primary); letter-spacing: 1.8px; font-size: 10px; font-weight: 700; }.workbench-header h1 { margin: 7px 0 9px; font-size: 24px; font-weight: 650; }.workbench-header p { color: var(--el-text-color-secondary); font-size: 12px; margin: 0; }.project-controls { display: flex; gap: 10px; }.project-controls .el-select { width: 220px; }.overview-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; }.overview-grid article { border: 1px solid var(--el-border-color-lighter); border-radius: 8px; background: var(--el-bg-color); padding: 18px 20px; display: flex; flex-direction: column; gap: 10px; }.overview-grid article>span { color: var(--el-text-color-secondary); font-size: 12px; }.overview-grid strong { font-size: 28px; font-weight: 650; }.overview-grid small { color: var(--el-text-color-secondary); font-size: 11px; }.workbench-tabs { min-width: 0; }.panel-toolbar { display: flex; justify-content: space-between; align-items: center; gap: 16px; margin: 10px 0 20px; }.panel-toolbar h2 { font-size: 16px; margin: 0 0 8px; }.panel-toolbar p, .helper { margin: 0; font-size: 12px; color: var(--el-text-color-secondary); line-height: 1.7; }.row-description { color: var(--el-text-color-secondary); font-size: 12px; margin: 5px 0 0; }.runtime-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(300px,1fr)); gap: 18px; }.runtime-card, .version-card { border: 1px solid var(--el-border-color-lighter); border-radius: 8px; padding: 20px; }.runtime-heading { display: flex; justify-content: space-between; gap: 12px; }.runtime-heading h3 { margin: 0; font-size: 16px; }.runtime-card p { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }.runtime-card details { margin-top: 20px; font-size: 12px; }pre { font: 12px/1.6 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 340px; overflow: auto; }code { font: 12px ui-monospace, monospace; overflow-wrap: anywhere; }.space { margin-bottom: 16px; }.version-card { margin-bottom: 16px; }.version-card>div { display: flex; justify-content: space-between; }.version-card p { font-size: 12px; color: var(--el-text-color-secondary); }.version-card summary { font-size: 12px; cursor: pointer; }.error-list { margin: 4px 0; padding-left: 18px; }.list-footer { display: flex; justify-content: flex-end; align-items: center; gap: 16px; color: var(--el-text-color-secondary); font-size: 12px; }.checks { padding-left: 18px; }.checks li { margin: 12px 0; }.detail-placeholder { min-height: 300px; }@media(max-width: 1000px) { .overview-grid { grid-template-columns: 1fr 1fr; }.workbench-header { align-items: flex-start; flex-direction: column; } }@media(max-width: 600px) { .skill-workbench { padding: 20px 16px; }.overview-grid { gap: 10px; }.project-controls { width: 100%; }.project-controls .el-select { flex: 1; }.panel-toolbar { align-items: flex-start; flex-direction: column; } }
</style>
