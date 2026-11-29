<template>
  <section class="run-detail">
    <header class="detail-heading"><div><el-button link @click="$emit('back')">← 返回工作台</el-button><h2>{{ run.name || run.planName || `运行 ${run.id}` }}</h2><p>运行 ID：{{ run.id }} · {{ dateText(run.createdAt) }}</p></div><div class="actions"><el-button :loading="refreshing" @click="$emit('refresh')">刷新</el-button><el-button :loading="downloading" @click="download">下载报告 JSON</el-button><el-button v-if="canCancelRun(run)" type="danger" plain :loading="cancelling" @click="cancel">取消运行</el-button></div></header>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />
    <el-alert v-if="run.errorMessage" :title="run.errorMessage" type="error" :closable="false" show-icon />
    <el-alert v-if="isRunActive(run)" title="运行尚未结束，当前结果不构成发布资格。取消后仍会确认外部请求状态并清理资源。" type="info" :closable="false" />
    <div class="summary-grid">
      <article><span>执行生命周期</span><el-tag :type="statusTone(run.status)">{{ labelOf(run.status) }}</el-tag><small>{{ run.endReason || run.reasonCode || '执行完成与业务通过分别判定' }}</small></article>
      <article><span>发布门禁</span><el-tag :type="statusTone(gate.status)">{{ labelOf(gate.status) }}</el-tag><small>{{ run.purpose === 'development' ? '开发试跑不生成发布资格' : '基于冻结策略与完整证据判定' }}</small></article>
      <article><span>执行进度</span><strong>{{ completedUnits }} / {{ totalUnits }}</strong><small>逻辑执行单元；重试不增加独立样本数</small></article>
      <article><span>费用 / 用量</span><strong>{{ costLabel }}</strong><small data-usage-tokens>{{ usage.tokens != null ? `${usage.tokens} Token` : 'Token 用量未提供' }}</small></article>
    </div>
    <el-tabs v-model="tab">
      <el-tab-pane label="结果与证据" name="results">
        <div v-if="gate.reasons?.length" class="reason-list"><h3>门禁判定原因</h3><div v-for="(reason,index) in gate.reasons" :key="index" class="reason"><el-tag :type="statusTone(gate.status)" size="small">{{ reason.code || '判定' }}</el-tag><span>{{ reason.message || reason }}</span><small v-if="reason.caseId">{{ reason.caseId }}</small></div></div>
        <el-table :data="units" row-key="id" class="units-table">
          <el-table-column type="expand"><template #default="{ row }"><div class="unit-evidence">
            <h4>断言结果</h4>
            <el-table v-if="assertionsOf(row).length" :data="assertionsOf(row)" size="small" border>
              <el-table-column label="断言" min-width="140"><template #default="{ row: assertion }">{{ assertion.name || assertion.id || assertion.type }}</template></el-table-column>
              <el-table-column label="判定" width="110"><template #default="{ row: assertion }"><el-tag :type="statusTone(assertion.status || assertion.outcome || (assertion.passed === true ? 'passed' : assertion.passed === false ? 'failed' : 'inconclusive'))" size="small">{{ labelOf(assertion.status || assertion.outcome || (assertion.passed === true ? 'passed' : assertion.passed === false ? 'failed' : 'inconclusive')) }}</el-tag></template></el-table-column>
              <el-table-column label="预期 / 实际" min-width="240"><template #default="{ row: assertion }"><pre>{{ jsonText({ expected: assertion.expected, actual: assertion.actual }) }}</pre></template></el-table-column>
              <el-table-column label="证据与原因" min-width="240"><template #default="{ row: assertion }">{{ assertion.message || assertion.reason || assertion.evidenceRef || '' }}<pre v-if="assertion.evidence">{{ jsonText(assertion.evidence) }}</pre><span v-else-if="!assertion.message && !assertion.reason && !assertion.evidenceRef">未提供</span></template></el-table-column>
            </el-table>
            <el-empty v-else description="尚无断言证据，不推定通过" :image-size="48" />
            <h4>执行尝试与证据记录</h4><pre class="json-panel">{{ jsonText({ attempts: row.attempts || [], evidence: row.evidence || row.evidenceRefs || [], events: row.events || [], artifacts: row.artifacts || [] }) }}</pre>
          </div></template></el-table-column>
          <el-table-column label="场景" min-width="220"><template #default="{ row }">{{ row.caseTitle || row.title || row.caseName || row.caseId || row.id }}</template></el-table-column>
          <el-table-column label="配置组" width="140"><template #default="{ row }">{{ groupLabel(row.group || row.configGroup || row.configuration) }}</template></el-table-column>
          <el-table-column label="重复序号" width="100"><template #default="{ row }">{{ row.repeatIndex ?? row.repeat ?? '—' }}</template></el-table-column>
          <el-table-column label="执行状态" width="110"><template #default="{ row }"><el-tag :type="statusTone(row.status)" size="small">{{ labelOf(row.status) }}</el-tag></template></el-table-column>
          <el-table-column label="测评结论" width="120"><template #default="{ row }"><el-tag :type="statusTone(row.outcome || row.verdict)" size="small">{{ labelOf(row.outcome || row.verdict) }}</el-tag></template></el-table-column>
          <template #empty><el-empty description="尚无执行单元证据" :image-size="70" /></template>
        </el-table>
      </el-tab-pane>
      <el-tab-pane label="对照与指标" name="metrics">
        <p class="helper">自然选用、流程遵循与业务结果分别查看。未提供或不可计算的指标不显示为 0；重复运行不视为独立业务样本。</p>
        <el-table :data="metricRows" border>
          <el-table-column prop="label" label="配置组" min-width="130" />
          <el-table-column label="有效 / 计划" width="120"><template #default="{row}">{{ row.valid ?? '—' }} / {{ row.planned ?? '—' }}</template></el-table-column>
          <el-table-column label="业务结果通过率" min-width="140"><template #default="{row}">{{ percent(row.resultPassRate) }}</template></el-table-column>
          <el-table-column label="流程遵循率" min-width="120"><template #default="{row}">{{ percent(row.behaviorPassRate) }}</template></el-table-column>
          <el-table-column label="触发召回率" min-width="120"><template #default="{row}">{{ percent(row.routing?.recall) }}</template></el-table-column>
          <el-table-column label="误触发率" min-width="110"><template #default="{row}">{{ percent(row.routing?.falsePositiveRate) }}</template></el-table-column>
          <el-table-column label="自然调用端到端" min-width="140"><template #default="{row}">{{ percent(row.routing?.endToEndPassRate) }}</template></el-table-column>
        </el-table>
        <h3>有效配对比较</h3>
        <el-table :data="comparisonRows"><el-table-column prop="label" label="对照" /><el-table-column prop="distinctCases" label="不同场景数" /><el-table-column prop="pairedExecutions" label="有效配对数" /><el-table-column label="候选通过率变化"><template #default="{row}">{{ row.deltaPp == null ? 'N/A' : `${row.deltaPp > 0 ? '+' : ''}${row.deltaPp} 个百分点` }}</template></el-table-column></el-table>
        <div class="metrics-grid"><article><h3>指标</h3><pre class="json-panel">{{ jsonText(gate.metrics || run.metrics || {}) }}</pre></article><article><h3>回归与覆盖</h3><pre class="json-panel">{{ jsonText({ regressions: gate.regressions || run.regressions || [], coverage: gate.coverage || run.coverage || {} }) }}</pre></article></div>
      </el-tab-pane>
      <el-tab-pane label="证据文件" name="artifacts"><p class="helper">文件下载经过项目鉴权和摘要校验。缺失或损坏的证据不会提供为完整报告。</p><el-table :data="run.report?.evidenceManifest || []"><el-table-column prop="path" label="文件" min-width="220" /><el-table-column prop="size" label="字节" width="100" /><el-table-column prop="sha256" label="SHA-256" min-width="200" show-overflow-tooltip /><el-table-column label="操作" width="100"><template #default="{row}"><el-button link type="primary" :loading="artifactLoading === row.path" @click="downloadArtifact(row)">下载</el-button></template></el-table-column><template #empty><el-empty description="尚无归档证据文件" :image-size="60" /></template></el-table></el-tab-pane>
      <el-tab-pane label="冻结配置" name="snapshot"><pre class="json-panel">{{ jsonText(run.snapshot || run.planSnapshot || run.config || {}) }}</pre><p class="helper">配置来自服务端运行快照，当前资产后续变更不会修改本次结果。</p></el-tab-pane>
      <el-tab-pane label="发布资格" name="qualification">
        <el-button :loading="qualificationLoading" @click="loadQualification">查询发布资格</el-button>
        <el-alert v-if="qualification?.status === 'unavailable'" :title="qualification.message || qualification.reason || '本次运行尚无可消费的发布资格'" type="warning" :closable="false" class="space" />
        <pre v-if="qualification" class="json-panel">{{ jsonText(qualification) }}</pre>
        <el-empty v-else description="点击查询，核验精确版本与适用范围" :image-size="70" />
        <p class="helper">发布流水线应使用自己的项目身份核验包摘要、运行组合和有效期，资格消费由服务端审计。报告显示通过不能替代资格核验。</p>
      </el-tab-pane>
    </el-tabs>
  </section>
</template>

<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { cancelSkillRun, getSkillArtifact, getSkillQualification, getSkillReport, saveSkillBlob, saveSkillReport } from '../../api/skillEvaluation'
import { canCancelRun, dateText, failureText, isRunActive, jsonText, labelOf, statusTone } from '../../utils/skillEvaluation'
const props = defineProps({ projectId: { type: [Number, String], required: true }, run: { type: Object, required: true }, refreshing: Boolean })
const emit = defineEmits(['back', 'refresh', 'updated'])
const tab = ref('results'); const error = ref(''); const downloading = ref(false); const cancelling = ref(false)
const qualification = ref(null); const qualificationLoading = ref(false)
const artifactLoading = ref('')
let disposed = false
onBeforeUnmount(() => { disposed = true })
const gate = computed(() => typeof props.run.gate === 'object' && props.run.gate ? props.run.gate : { status: props.run.gate || 'not_evaluated' })
const units = computed(() => props.run.units || props.run.report?.units || [])
const totalUnits = computed(() => props.run.totalUnits ?? props.run.report?.unitsTotal ?? gate.value.coverage?.planned ?? units.value.length)
const completedUnits = computed(() => props.run.completedUnits ?? props.run.report?.unitsCompleted ?? units.value.filter(unit => ['completed', 'finished', 'passed', 'failed', 'inconclusive', 'cancelled'].includes(unit.status)).length)
const usage = computed(() => props.run.usage || props.run.report?.usage || {})
const costLabel = computed(() => usage.value.cost == null ? '费用未知' : `${usage.value.currency || ''} ${usage.value.cost}${usage.value.estimated ? '（估算）' : ''}`)
const metricRows = computed(() => Object.entries(gate.value.metrics || props.run.metrics || {}).filter(([key]) => ['candidate', 'baseline', 'without_skill'].includes(key)).map(([key,value]) => ({ ...value, label: groupLabel(key) })))
const comparisonRows = computed(() => Object.entries((gate.value.metrics || props.run.metrics || {}).comparisons || {}).map(([key,value]) => ({ ...value, label: groupLabel(key) })))
function percent(value) { return typeof value === 'number' && Number.isFinite(value) ? `${Number(value.toFixed(2))}%` : 'N/A' }
function groupLabel(value) { return ({ candidate: '候选版本', baseline: '旧版基线', without_skill: '无目标 Skill' })[value] || value || '—' }
function assertionsOf(unit) { return unit.assertions || unit.assertionResults || unit.result?.assertions || [] }
async function download() {
  if (downloading.value) return
  downloading.value = true; error.value = ''
  try { const response = await getSkillReport(props.projectId, props.run.id); if (!disposed) saveSkillReport(response.data, props.run.id) }
  catch (reason) { if (!disposed) error.value = failureText(reason, '报告下载失败') }
  finally { if (!disposed) downloading.value = false }
}
async function cancel() {
  if (cancelling.value || !canCancelRun(props.run)) return
  cancelling.value = true; error.value = ''
  try {
    await ElMessageBox.confirm('停止派发新任务并请求终止本次运行。已发送的外部请求仍需确认和清理，已有证据会保留。', '取消运行', { confirmButtonText: '确认取消运行', cancelButtonText: '返回', type: 'warning' })
    if (disposed) return
    const response = await cancelSkillRun(props.projectId, props.run.id)
    if (!disposed) { emit('updated', response.data); emit('refresh') }
  } catch (reason) { if (!disposed && reason !== 'cancel' && reason !== 'close') error.value = failureText(reason) }
  finally { if (!disposed) cancelling.value = false }
}
async function loadQualification() {
  qualificationLoading.value = true; error.value = ''
  try { const response = await getSkillQualification(props.projectId, props.run.id); if (!disposed) qualification.value = response.data }
  catch (reason) { if (!disposed) error.value = failureText(reason) }
  finally { if (!disposed) qualificationLoading.value = false }
}
async function downloadArtifact(artifact) {
  if (artifactLoading.value) return
  artifactLoading.value = artifact.path; error.value = ''
  try { const blob = await getSkillArtifact(props.projectId, props.run.id, artifact.path); if (!disposed) saveSkillBlob(blob, String(artifact.path).split('/').pop()) }
  catch (reason) { if (!disposed) error.value = failureText(reason, '证据文件下载失败') }
  finally { if (!disposed) artifactLoading.value = '' }
}
</script>

<style scoped>
.run-detail { display: flex; flex-direction: column; gap: 18px; }.detail-heading { display: flex; justify-content: space-between; gap: 20px; align-items: center; }.detail-heading h2 { margin: 10px 0; font-size: 22px; }.detail-heading p, .helper { color: var(--el-text-color-secondary); font-size: 12px; line-height: 1.7; }.actions { display: flex; gap: 8px; flex-wrap: wrap; }.actions .el-button { margin-left: 0; }.summary-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; }.summary-grid article { border: 1px solid var(--el-border-color-lighter); border-radius: 8px; padding: 18px; display: flex; align-items: flex-start; flex-direction: column; gap: 12px; }.summary-grid article>span:first-child { font-size: 12px; color: var(--el-text-color-secondary); }.summary-grid strong { font-size: 20px; }.summary-grid small { color: var(--el-text-color-secondary); font-size: 11px; }.reason-list { padding: 16px; border-radius: 8px; background: var(--el-fill-color-light); margin-bottom: 18px; }.reason-list h3 { margin: 0 0 12px; font-size: 14px; }.reason { display: flex; align-items: center; gap: 10px; margin: 8px 0; }.unit-evidence { padding: 10px 22px 20px; }.unit-evidence h4 { margin: 12px 0; }.json-panel { max-height: 460px; overflow: auto; padding: 16px; background: var(--el-fill-color-light); border: 1px solid var(--el-border-color-lighter); border-radius: 6px; font: 12px/1.7 ui-monospace, monospace; white-space: pre-wrap; overflow-wrap: anywhere; }pre { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 12px; }.metrics-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }.metrics-grid h3 { font-size: 15px; }.space { margin-top: 16px; }@media(max-width: 900px) { .summary-grid { grid-template-columns: 1fr 1fr; }.detail-heading { align-items: flex-start; flex-direction: column; } }@media(max-width: 600px) { .summary-grid, .metrics-grid { grid-template-columns: 1fr; } }
</style>
