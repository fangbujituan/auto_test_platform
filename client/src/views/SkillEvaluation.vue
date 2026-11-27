<template>
  <MainLayout :show-project-switcher="false">
    <div id="skill-validation-preview" v-loading="loading" :aria-label="`${typeConfig.label} 测评详情`">
      <main v-if="evaluation" class="sv-main">
        <div class="sv-page-heading">
          <button type="button" class="sv-back-button" @click="backToList"><ArrowLeft aria-hidden="true" />返回列表</button>
          <div class="sv-heading-line">
            <h1 :title="`${evaluation.name}：${evaluation.objectValue}`">{{ evaluation.name }}：{{ evaluation.objectValue }}</h1>
            <el-tag v-if="evaluation.isDemo" type="info" size="small">演示</el-tag>
            <span class="sv-tag" :class="runStatusClass">{{ evaluationStatus(evaluation) }}</span>
          </div>
          <div class="sv-run-actions">
            <el-button v-if="canStartEvaluation(evaluation)" type="primary" :loading="mutation === 'start'" :disabled="!!mutation || !!loadError" @click="runEvaluation">开始测评</el-button>
            <el-button v-if="isActiveEvaluation(evaluation)" type="danger" plain :loading="mutation === 'cancel'" :disabled="!!mutation || evaluation.cancelRequested" @click="requestCancel">{{ evaluation.cancelRequested ? '取消中' : '取消执行' }}</el-button>
            <el-button :loading="loading" @click="loadDetail()">刷新</el-button>
          </div>
        </div>
        <el-alert v-if="evaluation.isDemo" title="演示数据，仅用于页面预览，不代表真实测评结果。" description="节点状态为静态示例，不会自动推进。" type="info" :closable="false" show-icon class="sv-error-banner" />
        <el-alert v-if="loadError" :title="loadError" description="当前显示上次读取的结果，请刷新重试。" type="error" :closable="false" show-icon class="sv-error-banner" />
        <el-alert v-if="evaluation.errorMessage" :title="evaluation.errorMessage" :type="evaluation.status === 'cancelled' ? 'info' : 'error'" :closable="false" show-icon class="sv-error-banner" />
        <div v-if="evaluation.source || evaluation.agentId" class="sv-configuration">
          <span v-if="evaluation.agentId"><span class="sv-config-label">执行 Agent</span>{{ evaluation.agentName || evaluation.agentId }}</span>
          <span v-if="evaluation.source?.value"><span class="sv-config-label">{{ evaluation.source.type === 'git' ? 'Git 仓库' : '服务端路径' }}</span>{{ evaluation.source.value }}</span>
          <span v-if="evaluation.source?.ref"><span class="sv-config-label">分支 / 标签</span>{{ evaluation.source.ref }}</span>
          <span v-if="evaluation.source?.subdir"><span class="sv-config-label">Skill 目录</span>{{ evaluation.source.subdir }}</span>
        </div>

        <template v-if="selectedStage">
          <section class="sv-progress-panel" aria-label="测评节点与状态">
            <div class="sv-step-buttons" :style="{ '--sv-stage-count': stages.length }">
              <button v-for="(stage, index) in stages" :key="stage.id" type="button" class="sv-step" :data-status="stage.status" :aria-pressed="selectedStageId === stage.id" :aria-current="stage.status === 'active' ? 'step' : undefined" :aria-label="`${stage.name}，${stageStatus(stage)}，查看详情`" @click="selectStage(stage)">
                <span class="sv-step-circle"><Check v-if="stage.status === 'complete'" aria-hidden="true" /><Warning v-else-if="stage.status === 'error'" aria-hidden="true" /><template v-else>{{ pad(index + 1) }}</template></span>
                <span class="sv-step-name">{{ stage.name }}</span>
                <span class="sv-step-meta">{{ stageStatus(stage) }}</span>
              </button>
            </div>
          </section>
          <div class="sv-section-title"><h2>节点详情</h2><span>选择节点，查看检查项与执行产物</span></div>
          <section class="sv-detail-layout" aria-label="节点选择与详情">
            <nav class="sv-node-list" aria-label="测评节点">
              <button v-for="(stage, index) in stages" :key="stage.id" type="button" class="sv-node" :data-status="stage.status" :aria-pressed="selectedStageId === stage.id" :aria-label="`${stage.name}，${stageStatus(stage)}，查看详情`" @click="selectStage(stage)">
                <span class="sv-node-icon"><component :is="stageIcons[stage.id] || Monitor" aria-hidden="true" /></span>
                <span class="sv-node-copy"><span class="sv-node-title">{{ pad(index + 1) }} <span class="sv-dot-separator">·</span>{{ stage.name }}</span><span class="sv-node-meta">{{ stageStatus(stage) }}</span></span>
                <span class="sv-node-arrow"><ArrowRight aria-hidden="true" /></span>
              </button>
            </nav>
            <article class="sv-detail-panel" aria-labelledby="sv-detail-title">
              <div class="sv-detail-heading">
                <div><div class="sv-eyebrow">{{ pad(selectedIndex + 1) }} / {{ pad(stages.length) }}</div><h2 id="sv-detail-title">{{ selectedStage.name }}</h2></div>
                <span class="sv-tag" :class="stageStatusClass(selectedStage)">{{ stageStatus(selectedStage) }}</span>
              </div>
              <p class="sv-goal">{{ selectedStage.goal || selectedStage.meta || '' }}</p>
              <div class="sv-tabs" role="tablist" aria-label="节点详情内容">
                <button v-for="(tab, index) in tabs" :id="`sv-tab-${tab.id}`" :key="tab.id" :ref="element => { tabButtons[index] = element }" type="button" role="tab" :aria-controls="`sv-content-${tab.id}`" :aria-selected="activeTab === tab.id" :tabindex="activeTab === tab.id ? 0 : -1" @click="activeTab = tab.id" @keydown="handleTabKeydown($event, index)">{{ tab.label }} <span v-if="tab.id === 'checks' && selectedStage.checks.length">{{ selectedStage.checks.length }}</span></button>
              </div>
              <div id="sv-content-checks" class="sv-tab-content" role="tabpanel" aria-labelledby="sv-tab-checks" tabindex="0" :hidden="activeTab !== 'checks'">
                <div v-if="selectedStage.summary" class="sv-check-summary"><span>{{ selectedStage.summary }}</span></div>
                <div v-if="selectedStage.id === 'report' && summaryMetrics.length" class="sv-result-summary">
                  <span v-for="metric in summaryMetrics" :key="metric.label">{{ metric.label }}<strong>{{ metric.value }}</strong></span>
                </div>
                <div v-for="(check, index) in selectedStage.checks" :key="`${index}-${check.name}`" class="sv-check-row" :data-check-state="checkState(check)">
                  <span class="sv-check-icon"><component :is="check.status === 'passed' ? CircleCheck : ['failed', 'error'].includes(check.status) ? Warning : Clock" aria-hidden="true" /></span>
                  <div class="sv-check-copy">
                    <strong>{{ check.name }}</strong>
                    <dl class="sv-check-values"><div><dt>预期</dt><dd><pre>{{ displayValue(check.expected) }}</pre></dd></div><div><dt>实际</dt><dd><pre>{{ displayValue(check.actual) }}</pre></dd></div></dl>
                  </div>
                  <span class="sv-check-value">{{ checkLabels[check.status] || check.status }}</span>
                </div>
                <div v-if="!selectedStage.checks.length && !selectedStage.summary && (selectedStage.id !== 'report' || !summaryMetrics.length)" class="sv-empty"><Document aria-hidden="true" /><strong>暂无检查结果</strong><p>节点执行后展示实际检查项与判定结果。</p></div>
              </div>
              <div id="sv-content-logs" class="sv-tab-content" role="tabpanel" aria-labelledby="sv-tab-logs" tabindex="0" :hidden="activeTab !== 'logs'">
                <div v-for="(log, index) in selectedStage.logs" :key="`${index}-${log.time}`" class="sv-log-row" :data-tone="log.level || 'info'"><time>{{ log.time || '—' }}</time><pre>{{ log.message }}</pre></div>
                <div v-if="!selectedStage.logs.length" class="sv-empty"><Clock aria-hidden="true" /><strong>暂无执行记录</strong><p>{{ evaluation.isDemo ? '该演示节点未配置执行记录。' : '执行记录会随任务运行自动更新。' }}</p></div>
              </div>
              <div id="sv-content-artifacts" class="sv-tab-content" role="tabpanel" aria-labelledby="sv-tab-artifacts" tabindex="0" :hidden="activeTab !== 'artifacts'">
                <div v-for="artifact in selectedStage.artifacts" :key="artifact.path || artifact.name" class="sv-artifact">
                  <span class="sv-artifact-icon"><Document aria-hidden="true" /></span>
                  <div class="sv-artifact-copy"><strong>{{ artifact.name }}</strong><p v-if="artifact.size !== undefined">{{ formatBytes(artifact.size) }}</p></div>
                  <el-button v-if="artifact.path" link type="primary" :loading="downloadingPath === artifact.path" :disabled="!!downloadingPath" @click="downloadArtifact(artifact)">下载</el-button>
                </div>
                <div v-if="!selectedStage.artifacts.length" class="sv-empty"><Document aria-hidden="true" /><strong>暂无产物</strong><p>节点生成的报告与结果文件会显示在这里。</p></div>
              </div>
            </article>
          </section>
        </template>
        <el-empty v-else description="暂无节点信息" />
        <div class="sv-accessible" aria-live="polite">{{ announcement }}</div>
      </main>
      <el-empty v-else-if="!loading" :description="loadError || '测评不存在或已删除'">
        <el-button @click="backToList">返回列表</el-button><el-button type="primary" @click="loadDetail()">重试</el-button>
      </el-empty>
    </div>
  </MainLayout>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Aim, ArrowLeft, ArrowRight, Check, CircleCheck, Clock, Document, Finished, Monitor, Warning } from '@element-plus/icons-vue'
import MainLayout from '../components/MainLayout.vue'
import { cancelEvaluation, downloadEvaluationArtifact, getEvaluation, startEvaluation } from '../api/evaluation'
import { canStartEvaluation, checkLabels, displayValue, errorMessage, evaluationStatus, evaluationTypes, isActiveEvaluation } from '../utils/evaluation'
import '../assets/skill-evaluation.css'

const route = useRoute()
const router = useRouter()
const evaluation = ref(null)
const loading = ref(false)
const loadError = ref('')
const mutation = ref('')
const downloadingPath = ref('')
const selectedStageId = ref('')
const activeTab = ref('checks')
const tabButtons = ref([])
const announcement = ref('')
const evaluationType = computed(() => route.meta.evaluationType || 'skill')
const typeConfig = computed(() => evaluationTypes[evaluationType.value])
const evaluationId = computed(() => String(route.params.evaluationId || ''))
const detailKey = computed(() => `${evaluationType.value}/${evaluationId.value}`)
const stages = computed(() => (evaluation.value?.stages || []).map(stage => ({ ...stage, checks: stage.checks || [], logs: stage.logs || [], artifacts: stage.artifacts || [] })))
const selectedIndex = computed(() => stages.value.findIndex(stage => stage.id === selectedStageId.value))
const selectedStage = computed(() => stages.value[selectedIndex.value])
const runStatusClass = computed(() => ({ queued: 'sv-active', running: 'sv-active', completed: 'sv-complete', failed: 'sv-error' })[evaluation.value?.status] || 'sv-neutral')
const tabs = [{ id: 'checks', label: '检查项' }, { id: 'logs', label: '执行记录' }, { id: 'artifacts', label: '产物' }]
const stageIcons = { prepare: Aim, execute: Monitor, grade: Finished, report: Document }
const summaryMetrics = computed(() => {
  const summary = evaluation.value?.summary || {}
  return [['total', '用例总数'], ['passed', '通过'], ['failed', '未通过'], ['errors', '错误'], ['skipped', '跳过']]
    .filter(([key]) => typeof summary[key] === 'number')
    .map(([key, label]) => ({ label, value: summary[key] }))
})
const pad = number => String(number).padStart(2, '0')
const stageStatus = stage => ({ pending: '待开始', active: '进行中', complete: '已完成', error: '失败', cancelled: '已取消' })[stage.status] || '未知'
const stageStatusClass = stage => ({ complete: 'sv-complete', active: 'sv-active', error: 'sv-error' })[stage.status] || 'sv-neutral'
const checkState = check => check.status === 'passed' ? 'complete' : ['failed', 'error'].includes(check.status) ? 'error' : 'pending'
let controller
let timer
let requestId = 0
let disposed = false

function clearRefresh() { window.clearTimeout(timer) }
function scheduleRefresh() {
  clearRefresh()
  if (!disposed && isActiveEvaluation(evaluation.value)) {
    timer = window.setTimeout(() => {
      if (document.hidden) scheduleRefresh()
      else loadDetail(false)
    }, 2000)
  }
}

async function loadDetail(showLoading = true) {
  if (disposed || !evaluationId.value || route.name !== `${typeConfig.value.routeName}Detail`) return
  clearRefresh()
  controller?.abort()
  controller = new AbortController()
  const current = ++requestId
  loading.value = showLoading
  loadError.value = ''
  try {
    const response = await getEvaluation(evaluationId.value, controller.signal)
    if (disposed || current !== requestId) return
    if (response.data?.type !== evaluationType.value) {
      evaluation.value = null
      loadError.value = '该测评不属于当前测评类型'
      return
    }
    evaluation.value = response.data
    if (!stages.value.some(stage => stage.id === selectedStageId.value)) {
      selectedStageId.value = (stages.value.find(stage => stage.status === 'active') || stages.value[0])?.id || ''
    }
    document.title = `${evaluation.value.name}：${evaluation.value.objectValue} - Auto P`
    scheduleRefresh()
  } catch (error) {
    if (disposed || current !== requestId || error.code === 'ERR_CANCELED') return
    if ([403, 404].includes(error.response?.status)) evaluation.value = null
    loadError.value = errorMessage(error, '加载测评详情失败，请重试')
  } finally {
    if (!disposed && current === requestId) loading.value = false
  }
}

watch([evaluationType, evaluationId], () => {
  evaluation.value = null
  selectedStageId.value = ''
  activeTab.value = 'checks'
  mutation.value = ''
  loadDetail()
}, { immediate: true })

function selectStage(stage) {
  selectedStageId.value = stage.id
  announcement.value = `已查看${stage.name}详情。`
}
function backToList() { router.push({ name: typeConfig.value.routeName, query: route.query }) }

async function runEvaluation() {
  if (mutation.value || !canStartEvaluation(evaluation.value)) return
  const id = evaluationId.value
  const key = detailKey.value
  mutation.value = 'start'
  try {
    const response = await startEvaluation(id)
    if (disposed || key !== detailKey.value) return
    ElMessage.success('测评已加入执行队列')
    applyMutationResult(response.data)
  } catch (error) {
    if (!disposed && key === detailKey.value) ElMessage.error(errorMessage(error, '启动测评失败'))
  } finally {
    if (!disposed && key === detailKey.value) mutation.value = ''
  }
}
async function requestCancel() {
  if (mutation.value || !isActiveEvaluation(evaluation.value) || evaluation.value.cancelRequested) return
  const id = evaluationId.value
  const key = detailKey.value
  mutation.value = 'cancel'
  try {
    const response = await cancelEvaluation(id)
    if (disposed || key !== detailKey.value) return
    ElMessage.success('已提交取消请求')
    applyMutationResult(response.data)
  } catch (error) {
    if (!disposed && key === detailKey.value) ElMessage.error(errorMessage(error, '取消执行失败'))
  } finally {
    if (!disposed && key === detailKey.value) mutation.value = ''
  }
}

function applyMutationResult(record) {
  // POST 返回已保存的状态；终止较早的 GET，避免其覆盖刚完成的操作。
  requestId++
  controller?.abort()
  loading.value = false
  loadError.value = ''
  evaluation.value = record
  scheduleRefresh()
}

async function downloadArtifact(artifact) {
  if (downloadingPath.value) return
  downloadingPath.value = artifact.path
  try { await downloadEvaluationArtifact(evaluationId.value, artifact) }
  catch (error) { if (!disposed) ElMessage.error(errorMessage(error, '下载产物失败')) }
  finally { if (!disposed) downloadingPath.value = '' }
}
function formatBytes(size) {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}
async function handleTabKeydown(event, index) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1 : (index + (event.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length
  activeTab.value = tabs[next].id
  await nextTick()
  tabButtons.value[next]?.focus()
}
onBeforeUnmount(() => { disposed = true; requestId++; controller?.abort(); clearRefresh() })
</script>
