<template>
  <div v-if="report">
    <el-descriptions :column="3" border size="small">
      <el-descriptions-item label="运行状态">{{ runPresentation(report).label }}</el-descriptions-item>
      <el-descriptions-item label="验证结论">{{ runPresentation(report).verdictLabel }}</el-descriptions-item>
      <el-descriptions-item label="报告 / 门禁">{{ report.report_status || 'unknown' }} / {{ report.gate || 'blocked' }}</el-descriptions-item>
      <el-descriptions-item label="验证完整度">{{ formatRate(report.result?.stats?.completeness) }}</el-descriptions-item>
      <el-descriptions-item label="HTTP 尝试">{{ report.result?.stats?.attempts ?? 'N/A' }}</el-descriptions-item>
      <el-descriptions-item label="环境 ID">{{ Object.prototype.hasOwnProperty.call(report.source || {}, 'environment_id') ? (report.source.environment_id ?? '默认环境') : '历史版本未采集' }}</el-descriptions-item>
      <el-descriptions-item label="耗时">{{ (report.result?.duration ?? report.duration) == null ? 'N/A' : (report.result?.duration ?? report.duration).toFixed(2) + 's' }}</el-descriptions-item>
      <el-descriptions-item label="通过率">{{ formatRate(report.result?.stats?.pass_rate) }}</el-descriptions-item>
      <el-descriptions-item label="逻辑步骤数">{{ report.result?.total ?? report.total_cases ?? 'N/A' }}</el-descriptions-item>
      <el-descriptions-item label="Run ID" :span="3">{{ report.run_id || '历史记录无 Run ID' }}</el-descriptions-item>
    </el-descriptions>
    <el-alert v-if="!report.result" title="此历史记录未保存完整引擎证据，无法判断为验证通过" type="warning" :closable="false" />
    <el-alert v-for="step in disabledSteps" :key="step.id" :title="`步骤 #${step.id} 已停用，不计入本次执行统计`" type="info" :closable="false" />
    <el-button v-if="report.run_id && projectId" size="small" @click="loadSnapshot">查看本次配置快照</el-button>
    <el-select v-model="filter" placeholder="步骤状态" size="small"><el-option v-for="state in ['全部', 'failed', 'error', 'skipped', 'unverified', 'passed']" :key="state" :label="state" :value="state" /></el-select>
    <ResponseBodyViewer v-if="snapshot" :text="json(snapshot)" json label="本次配置快照（脱敏）" />
    <el-collapse>
      <el-collapse-item v-for="(step, index) in pageSteps" :key="step.instance_id || index" :name="index">
        <template #title>
          <span>{{ (page - 1) * 20 + index + 1 }}. {{ step.name || step.case_name }} · {{ stepTypes[step.step_type] || '请求' }} · {{ step.status }} · 第 {{ (step.iteration_index ?? 0) + 1 }} 轮</span>
        </template>
        <el-alert v-if="step.error || step.reason || step.error_message" :title="step.error || step.reason || step.error_message" type="warning" :closable="false" />
        <p>步骤 {{ step.step_id || '历史版本未采集' }} · 实例 {{ step.instance_id || '历史版本未采集' }}</p>
        <p v-if="step.workflow_path?.length">编排路径：{{ step.workflow_path.join(' → ') }}</p>
        <a v-if="step.api_id && projectId" :href="`/projects/${projectId}?api_id=${step.api_id}${step.case_id ? '&case_id=' + step.case_id : ''}`" target="_blank" rel="noopener">查看来源当前配置 ↗</a>
        <el-tabs>
          <el-tab-pane lazy label="断言">
            <el-table :data="step.assertions || []" size="small" empty-text="无断言证据">
              <el-table-column prop="name" label="名称" />
              <el-table-column label="结果" width="90"><template #default="{ row }">{{ row.error ? '错误' : row.passed ? '通过' : '失败' }}</template></el-table-column>
              <el-table-column label="预期"><template #default="{ row }">{{ json(row.expected) }}</template></el-table-column>
              <el-table-column label="实际"><template #default="{ row }">{{ json(row.actual) }}</template></el-table-column>
              <el-table-column prop="message" label="说明" />
              <el-table-column prop="error" label="错误" />
            </el-table>
          </el-tab-pane>
          <el-tab-pane lazy label="Python 脚本与日志"><ApiScriptResults :scripts="step.scripts || []" /></el-tab-pane>
          <el-tab-pane v-if="step.step_type && step.step_type !== 'request'" lazy label="步骤输出">
            <ResponseBodyViewer :text="json(step.output)" json label="步骤输出" />
          </el-tab-pane>
          <el-tab-pane lazy v-for="entry in evidenceTabs" :key="entry.key" :label="entry.label">
            <ResponseBodyViewer :text="json(step[entry.key] ?? (entry.key === 'response' ? step.actual_response : null))" json :label="entry.label" />
          </el-tab-pane>
        </el-tabs>
      </el-collapse-item>
    </el-collapse>
    <el-pagination v-model:current-page="page" :page-size="20" :total="filteredSteps.length" layout="prev, pager, next, total" />
  </div>
</template>
<script setup>
import { computed, ref, watch, defineAsyncComponent } from 'vue'
import { runPresentation, formatRate } from '../../utils/apiEngine'
import ApiScriptResults from '../ApiScriptResults.vue'
const ResponseBodyViewer = defineAsyncComponent(() => import('../ResponseBodyViewer.vue'))
import { getAutomationSnapshot } from '../../api/automation'
const props = defineProps({ report: Object, projectId: Number })
const snapshot = ref(null), filter = ref('全部'), page = ref(1)
watch(filter, () => { page.value = 1 })
watch(() => props.report, () => { snapshot.value = null; filter.value = '全部'; page.value = 1 })
const loadSnapshot = async () => {
  const runId = props.report.run_id
  const response = await getAutomationSnapshot(props.projectId, props.report.task_id, runId)
  if (props.report.run_id === runId) snapshot.value = response.data
}
const filteredSteps = computed(() => steps.value.filter(step => filter.value === '全部' || step.status === filter.value))
const steps = computed(() => props.report?.result?.steps || props.report?.details || [])
const pageSteps = computed(() => filteredSteps.value.slice((page.value - 1) * 20, page.value * 20))
const disabledSteps = computed(() => (props.report?.source?.steps || []).filter(step => step.enabled === false || step.effective_enabled === false))
const stepTypes = { request: '请求', group: '分组', if: '条件分支', for: 'For 循环', foreach: 'ForEach 循环', script: '脚本', database: '数据库', wait: '等待', scenario: '引用场景' }
const evidenceTabs = [{ key: 'request', label: '请求' }, { key: 'response', label: '响应' }, { key: 'extracts', label: '变量提取' }, { key: 'attempts', label: 'HTTP 尝试' }]
const json = value => value == null ? '无记录' : JSON.stringify(value, null, 2)
</script>
<style scoped>
pre { font-size: 12px; line-height: 20px; white-space: pre-wrap; overflow-wrap: anywhere; max-height: 450px; overflow: auto; }
.el-alert { margin-top: 12px; }
</style>
