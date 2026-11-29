<template>
  <main-layout :show-project-switcher="false">
    <div class="dashboard-page">
      <div class="dashboard-inner">
        <header class="dashboard-heading">
          <div>
            <div class="eyebrow">
              <span class="eyebrow-mark" /> QUALITY INSIGHTS
              <span class="eyebrow-separator">/</span> ATP
            </div>
            <h1>质量指标看板<span class="heading-dot">.</span></h1>
            <p>从测试资产到执行结果，让每一次交付有据可依。</p>
          </div>
          <div class="heading-actions">
            <span class="sync-status" :class="{ stale }"
              ><i />{{
                stale
                  ? '数据待更新'
                  : loading
                    ? '正在同步'
                    : snapshot
                      ? '数据已同步'
                      : '等待连接'
              }}</span
            ><el-button
              :icon="Download"
              :disabled="!snapshot || loading || stale"
              @click="exportSnapshot"
              >导出看板</el-button
            >
          </div>
        </header>
        <section class="filter-bar" aria-label="看板筛选">
          <div class="filter-left">
            <el-icon class="filter-icon"><Filter /></el-icon
            ><el-select
              v-model="projectId"
              class="dashboard-project-filter"
              aria-label="项目范围"
              filterable
              placeholder="全部可访问项目"
              ><el-option label="全部可访问项目" value="" /><el-option
                v-for="project in projects"
                :key="project.id"
                :label="project.name"
                :value="project.id" /></el-select
            ><span class="filter-divider" /><el-radio-group
              v-model="days"
              aria-label="统计时间范围"
              size="small"
              ><el-radio-button
                v-for="value in [7, 14, 30, 90]"
                :key="value"
                :value="value"
                >近 {{ value }} 天</el-radio-button
              ></el-radio-group
            >
          </div>
          <div class="filter-right">
            <span class="updated-at">{{ updatedLabel }}</span
            ><el-switch
              v-model="autoRefresh"
              aria-label="每60秒自动刷新"
              size="small"
            /><span class="auto-label">自动刷新</span
            ><el-button
              :icon="Refresh"
              :loading="loading"
              circle
              aria-label="刷新指标"
              title="刷新指标"
              @click="refresh()"
            />
          </div>
        </section>
        <el-alert
          v-if="error"
          class="dashboard-alert"
          :title="
            stale
              ? `刷新失败，当前显示上次快照：${error}`
              : `指标加载失败：${error}`
          "
          type="error"
          :closable="false"
          show-icon
          ><el-button text type="danger" @click="refresh()"
            >重新加载</el-button
          ></el-alert
        >
        <template v-if="snapshot">
          <div class="section-caption">
            <span>质量概览</span><small>{{ dateRange }} · 执行按步骤统计</small>
          </div>
          <section class="metric-grid" aria-label="核心质量指标">
            <article
              v-for="metric in metrics"
              :key="metric.key"
              class="metric-card"
              :class="metric.accent"
            >
              <div class="metric-title">
                <span>{{ metric.label }}</span
                ><el-icon><component :is="metric.icon" /></el-icon>
              </div>
              <div class="metric-value">
                {{ metric.value
                }}<small v-if="metric.unit && metric.value !== '—'">{{
                  metric.unit
                }}</small>
              </div>
              <div class="metric-bottom">
                <span :class="metric.trend.tone">{{ metric.trend.text }}</span
                ><small>{{ metric.note }}</small>
              </div>
              <div class="metric-decoration" />
            </article>
          </section>
          <section class="asset-strip" aria-label="测试资产">
            <div v-for="asset in assets" :key="asset.key" class="asset-item">
              <el-icon><component :is="asset.icon" /></el-icon>
              <div>
                <span>{{ asset.label }}</span
                ><strong>{{ number(stats[asset.key]) }}</strong>
              </div>
            </div>
          </section>
          <section class="analytics-grid">
            <article class="dashboard-panel trend-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker" />测试执行趋势</h2>
                  <p>执行量与通过率，观察质量变化</p>
                </div>
                <div class="panel-badge">{{ days }} 天</div>
              </div>
              <div class="trend-chart">
                <dashboard-chart
                  :option="trend"
                  :empty="!stats.execution_count"
                  :label="`近${days}天步骤执行量及通过率趋势`"
                />
              </div>
              <div class="trend-footer">
                <div>
                  <i class="legend-dot passed" />通过
                  <strong>{{ number(outcomeCount('passed')) }}</strong>
                </div>
                <div>
                  <i class="legend-dot failed" />失败 / 错误
                  <strong>{{
                    number(outcomeCount('failed') + outcomeCount('error'))
                  }}</strong>
                </div>
                <div>
                  <i class="legend-dot skipped" />跳过 / 其他
                  <strong>{{
                    number(
                      stats.execution_count -
                        outcomeCount('passed') -
                        outcomeCount('failed') -
                        outcomeCount('error'),
                    )
                  }}</strong>
                </div>
                <span>无执行日期的通过率不计算</span>
              </div>
            </article>
            <article class="dashboard-panel outcome-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker teal" />执行结果分布</h2>
                  <p>当前时间范围 · 步骤结果</p>
                </div>
                <el-icon class="subtle-icon"><PieChart /></el-icon>
              </div>
              <div class="outcome-chart">
                <dashboard-chart
                  :option="outcomes"
                  :empty="!stats.execution_count"
                  label="执行结果分布"
                />
                <div v-if="stats.execution_count" class="ring-center">
                  <strong>{{ percent(stats.pass_rate) }}</strong
                  ><span>步骤通过率</span>
                </div>
              </div>
              <div class="outcome-legend">
                <div
                  v-for="item in snapshot.execution_distribution"
                  :key="item.status"
                >
                  <span
                    ><i
                      class="legend-dot"
                      :style="{ background: statusMeta[item.status]?.color }"
                    />{{ statusMeta[item.status]?.label || item.status }}</span
                  ><strong>{{ number(item.count) }}</strong>
                </div>
              </div>
            </article>
          </section>
          <section class="detail-grid">
            <article class="dashboard-panel projects-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker" />项目质量概况</h2>
                  <p>接口与用例为启用资产，执行质量遵循所选时间范围</p>
                </div>
                <el-button
                  text
                  class="panel-link"
                  @click="router.push('/projects')"
                  >项目管理 <el-icon><ArrowRight /></el-icon
                ></el-button>
              </div>
              <el-table
                :data="snapshot.project_health"
                class="dashboard-table"
                :max-height="300"
                empty-text="当前范围没有可访问的项目"
              >
                <el-table-column label="项目" min-width="145"
                  ><template #default="{ row }"
                    ><button class="project-name" @click="openProject(row)">
                      <span class="project-avatar">{{
                        row.name?.slice(0, 1)
                      }}</span
                      ><span>{{ row.name }}</span>
                    </button></template
                  ></el-table-column
                >
                <el-table-column label="接口 / 用例" width="105" align="center"
                  ><template #default="{ row }"
                    ><span class="table-number"
                      >{{ number(row.api_count) }} <span class="slash">/</span>
                      {{ number(row.test_case_count) }}</span
                    ></template
                  ></el-table-column
                >
                <el-table-column
                  label="执行步骤"
                  prop="execution_count"
                  width="90"
                  align="center"
                />
                <el-table-column label="通过率" width="135"
                  ><template #default="{ row }"
                    ><div class="rate-cell">
                      <el-progress
                        v-if="row.pass_rate != null"
                        :percentage="row.pass_rate"
                        :stroke-width="5"
                        :show-text="false"
                        :color="rateColor(row.pass_rate)"
                      /><span
                        :style="{
                          color:
                            row.pass_rate == null
                              ? undefined
                              : rateColor(row.pass_rate),
                        }"
                        >{{ percent(row.pass_rate) }}</span
                      >
                    </div></template
                  ></el-table-column
                >
                <el-table-column label="待处理缺陷" width="105" align="center"
                  ><template #default="{ row }"
                    ><button
                      class="bug-count"
                      :class="{ 'has-bugs': row.open_bug_count > 0 }"
                      @click="openProject(row, 'BugManagement')"
                    >
                      {{ number(row.open_bug_count) }}
                    </button></template
                  ></el-table-column
                >
                <el-table-column label="接口覆盖" width="90" align="right"
                  ><template #default="{ row }">{{
                    percent(row.api_coverage)
                  }}</template></el-table-column
                >
              </el-table>
              <div class="panel-footnote">
                接口覆盖率 = 已绑定管理用例或自动化步骤的接口 / 启用接口数
              </div>
            </article>
            <article class="dashboard-panel bugs-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker coral" />缺陷与用例</h2>
                  <p>当前项目范围 · 全部状态</p>
                </div>
                <el-icon class="subtle-icon"><Warning /></el-icon>
              </div>
              <div class="bug-summary">
                <div>
                  <strong>{{ number(stats.open_bug_count) }}</strong
                  ><span>待处理缺陷</span>
                </div>
                <div class="critical-summary">
                  <strong>{{ number(stats.critical_bug_count) }}</strong
                  ><span>高优先级待处理缺陷</span>
                </div>
              </div>
              <div class="distribution-bars">
                <div
                  v-for="(item, index) in snapshot.bug_distribution"
                  :key="item.status"
                  class="distribution-row"
                >
                  <span>{{ bugLabels[item.status] || item.status }}</span>
                  <div class="mini-bar">
                    <i
                      :style="{
                        width: `${stats.bug_count ? (item.count / stats.bug_count) * 100 : 0}%`,
                        background: bugColors[index % bugColors.length],
                      }"
                    />
                  </div>
                  <strong>{{ number(item.count) }}</strong>
                </div>
              </div>
              <div class="case-status">
                <span>管理用例状态</span>
                <div v-if="snapshot.case_distribution?.length">
                  <el-tag
                    v-for="item in snapshot.case_distribution"
                    :key="item.status"
                    type="info"
                    effect="plain"
                    size="small"
                    >{{ item.status }} <b>{{ number(item.count) }}</b></el-tag
                  >
                </div>
                <small v-else>暂无管理用例</small>
              </div>
            </article>
          </section>
          <section class="operations-grid">
            <article class="dashboard-panel executions-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker" />最近执行</h2>
                  <p>接口执行与自动化批次，点击查看摘要</p>
                </div>
                <span class="panel-badge"
                  >最近 {{ snapshot.recent_executions.length }} 条</span
                >
              </div>
              <el-table
                :data="snapshot.recent_executions"
                class="dashboard-table"
                :max-height="330"
                empty-text="所选时间范围暂无执行记录"
              >
                <el-table-column
                  label="执行名称"
                  min-width="160"
                  show-overflow-tooltip
                  ><template #default="{ row }"
                    ><button
                      class="execution-name"
                      @click="selectedExecution = row"
                    >
                      {{ row.name }}
                    </button></template
                  ></el-table-column
                >
                <el-table-column
                  label="项目 / 来源"
                  min-width="135"
                  show-overflow-tooltip
                  ><template #default="{ row }"
                    ><div class="execution-project">
                      {{ row.project_name
                      }}<small>{{ sourceLabel(row.source) }}</small>
                    </div></template
                  ></el-table-column
                >
                <el-table-column label="结果" width="90"
                  ><template #default="{ row }"
                    ><span
                      class="status-chip"
                      :class="statusMeta[row.status]?.tone || 'info'"
                      ><i />{{
                        statusMeta[row.status]?.label || row.status
                      }}</span
                    ></template
                  ></el-table-column
                >
                <el-table-column label="耗时" width="85" align="right"
                  ><template #default="{ row }">{{
                    duration(row.duration)
                  }}</template></el-table-column
                >
                <el-table-column label="执行时间" min-width="155" align="right"
                  ><template #default="{ row }"
                    ><span class="execution-time">{{
                      row.created_at?.replace('T', ' ').slice(0, 19)
                    }}</span></template
                  ></el-table-column
                >
              </el-table>
              <div class="panel-footnote">
                平均步骤耗时 <b>{{ duration(stats.avg_duration) }}</b
                ><span> · </span>批次耗时与步骤耗时分别统计
              </div>
            </article>
            <article class="dashboard-panel automation-panel">
              <div class="panel-header">
                <div>
                  <h2><span class="panel-marker teal" />自动化运行</h2>
                  <p>任务资产与所选时间内的批次</p>
                </div>
                <el-icon class="subtle-icon"><Timer /></el-icon>
              </div>
              <div class="automation-main">
                <div class="automation-icon"><VideoPlay /></div>
                <div>
                  <strong>{{ number(snapshot.automation.task_count) }}</strong
                  ><span>自动化任务</span>
                </div>
                <span class="enabled-tag"
                  >{{ number(snapshot.automation.enabled_count) }} 已启用</span
                >
              </div>
              <div class="automation-counters">
                <div>
                  <strong>{{
                    number(snapshot.automation.execution_count)
                  }}</strong
                  ><span>执行批次</span>
                </div>
                <div>
                  <strong>{{
                    number(snapshot.automation.running_count)
                  }}</strong
                  ><span>正在执行</span>
                </div>
              </div>
              <div class="automation-note">
                <el-icon><InfoFilled /></el-icon
                ><span>{{
                  stats.critical_bug_count > 0
                    ? `有 ${stats.critical_bug_count} 个高优先级缺陷待处理，建议优先处理。`
                    : stats.execution_count
                      ? '保持持续测试，及时关注失败与错误步骤。'
                      : '创建自动化任务并执行后，即可持续追踪质量变化。'
                }}</span>
              </div>
              <el-button
                class="automation-action"
                :disabled="!snapshot.project_health.length"
                @click="
                  openProject(
                    snapshot.project_health[0],
                    'AutomationManagement',
                  )
                "
                >进入自动化管理 <el-icon><ArrowRight /></el-icon
              ></el-button>
            </article>
          </section>
          <section class="dashboard-panel evaluation-panel">
            <div class="evaluation-heading">
              <div>
                <h2><span class="panel-marker violet" />AI 测评</h2>
                <p>Agent / CLI：当前用户、当前时间范围；Skill：按项目进入工作台</p>
              </div>
              <span class="panel-badge"
                >Agent / CLI · 近 {{ days }} 天
                {{ number(legacyEvaluations.total) }} 项</span
              >
            </div>
            <div class="evaluation-cards">
              <button
                v-for="item in evaluationCards"
                :key="item.type"
                class="evaluation-card"
                @click="openEvaluation(item)"
              >
                <div class="evaluation-icon" :class="item.type">
                  <el-icon><component :is="item.icon" /></el-icon>
                </div>
                <div>
                  <span>{{ item.label }}</span
                  ><strong v-if="item.isWorkspace">项目工作台</strong><strong v-else
                    >{{ number(item.total) }} <small>项测评</small></strong
                  >
                </div>
                <div class="evaluation-meta">
                  <span v-if="item.isWorkspace">{{ projectId ? '打开所选项目' : '选择项目查看' }}</span><span v-else>{{ number(item.completed) }} 已完成</span
                  ><el-icon><ArrowRight /></el-icon>
                </div>
              </button>
            </div>
          </section>
          <div class="evaluation-summary">
            <span>个人 Agent / CLI（不含 Skill）</span>
            <span
              >已完成 <b>{{ number(legacyEvaluations.completed) }}</b></span
            ><span
              >执行中 <b>{{ number(legacyEvaluations.running) }}</b></span
            ><span
              >待执行 <b>{{ number(legacyEvaluations.pending) }}</b></span
            ><span
              >失败 <b>{{ number(legacyEvaluations.failed) }}</b></span
            ><span
              >断言通过率 <b>{{ percent(legacyEvaluations.pass_rate) }}</b> ·
              {{ number(legacyEvaluations.check_count) }} 个断言</span
            >
          </div>
          <footer class="dashboard-source">
            <span
              ><el-icon><Connection /></el-icon> 数据来自平台数据库 ·
              当前可访问项目 · 启用资产</span
            ><span>通过率 = 通过 / 全部步骤（含跳过） · 自动刷新 60 秒</span>
          </footer>
        </template>
        <div
          v-else-if="loading"
          class="dashboard-skeleton"
          aria-label="正在加载指标"
        >
          <el-skeleton :rows="12" animated />
        </div>
        <el-empty v-else-if="error" description="暂时无法获取指标，请重试" />
      </div>
    </div>
    <el-dialog
      :model-value="Boolean(selectedExecution)"
      title="执行摘要"
      width="560px"
      class="execution-dialog"
      @close="selectedExecution = null"
      ><template v-if="selectedExecution"
        ><el-descriptions :column="2" border
          ><el-descriptions-item label="执行名称" :span="2">{{
            selectedExecution.name
          }}</el-descriptions-item
          ><el-descriptions-item label="所属项目">{{
            selectedExecution.project_name
          }}</el-descriptions-item
          ><el-descriptions-item label="来源">{{
            sourceLabel(selectedExecution.source)
          }}</el-descriptions-item
          ><el-descriptions-item label="步骤数">{{
            number(selectedExecution.total)
          }}</el-descriptions-item
          ><el-descriptions-item label="批次耗时">{{
            duration(selectedExecution.duration)
          }}</el-descriptions-item
          ><el-descriptions-item label="通过">{{
            number(selectedExecution.passed)
          }}</el-descriptions-item
          ><el-descriptions-item label="失败 / 错误">{{
            number(
              (selectedExecution.failed || 0) + (selectedExecution.error || 0),
            )
          }}</el-descriptions-item
          ><el-descriptions-item label="执行时间" :span="2">{{
            selectedExecution.created_at
          }}</el-descriptions-item></el-descriptions
        >
        <div class="dialog-actions">
          <el-button type="primary" @click="openExecutionModule"
            >打开所属模块 <el-icon><ArrowRight /></el-icon
          ></el-button></div></template
    ></el-dialog>
  </main-layout>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  Connection,
  Cpu,
  DataLine,
  Document,
  Download,
  Filter,
  Folder,
  FolderOpened,
  InfoFilled,
  MagicStick,
  Monitor,
  PieChart,
  Refresh,
  Timer,
  TrendCharts,
  VideoPlay,
  Warning,
} from '@element-plus/icons-vue'
import MainLayout from '../components/MainLayout.vue'
import DashboardChart from '../components/dashboard/DashboardChart.vue'
import { useDashboard } from '../composables/useDashboard'
import {
  bugLabels,
  comparisonText,
  dashboardCsv,
  dashboardEvaluationCards,
  legacyEvaluationSummary,
  duration,
  number,
  percent,
  statusMeta,
} from '../utils/dashboard'
import { distributionOption, trendOption } from '../utils/dashboardCharts'
import '../assets/dashboard.css'
import { skillWorkbenchLocation } from '../utils/skillEvaluation'

const router = useRouter()
const {
  days,
  projectId,
  autoRefresh,
  snapshot,
  projects,
  loading,
  error,
  updatedAt,
  stale,
  refresh,
} = useDashboard()
const selectedExecution = ref(null)
const stats = computed(() => snapshot.value?.stats || {})
const dateRange = computed(
  () =>
    `${snapshot.value?.filters.start_date} — ${snapshot.value?.filters.end_date}`,
)
const updatedLabel = computed(() =>
  updatedAt.value
    ? `更新于 ${updatedAt.value.replace('T', ' ').slice(11, 19)}`
    : '每 60 秒同步',
)
const outcomeCount = (status) =>
  snapshot.value?.execution_distribution?.find((i) => i.status === status)
    ?.count || 0
const trend = computed(() => trendOption(snapshot.value?.execution_trend))
const outcomes = computed(() =>
  distributionOption(snapshot.value?.execution_distribution),
)
const bugColors = ['#ed8794', '#edb163', '#55bda3', '#96a5c0', '#a78bda']
const rateColor = (value) =>
  value >= 90 ? '#20a781' : value >= 70 ? '#dc9a3e' : '#e46d79'
const metrics = computed(() => [
  {
    key: 'execution',
    label: '执行步骤总数',
    value: number(stats.value.execution_count),
    unit: '次',
    icon: DataLine,
    accent: 'blue',
    trend: comparisonText(snapshot.value.comparison.execution_count),
    note: '所选时间范围',
  },
  {
    key: 'pass',
    label: '测试通过率',
    value: percent(stats.value.pass_rate),
    icon: TrendCharts,
    accent: 'green',
    trend: comparisonText(snapshot.value.comparison.pass_rate, 'rate'),
    note: '通过 / 全部步骤',
  },
  {
    key: 'bugs',
    label: '待处理缺陷',
    value: number(stats.value.open_bug_count),
    unit: '个',
    icon: Warning,
    accent: 'coral',
    trend: {
      text: `${number(stats.value.critical_bug_count)} 个高优缺陷`,
      tone: stats.value.critical_bug_count ? 'bad' : 'neutral',
    },
    note: '全部时间累计',
  },
  {
    key: 'coverage',
    label: '接口绑定覆盖率',
    value: percent(stats.value.api_coverage),
    icon: Connection,
    accent: 'violet',
    trend: { text: `${number(stats.value.api_count)} 个接口`, tone: 'neutral' },
    note: '基于真实用例绑定',
  },
])
const assets = [
  { key: 'project_count', label: '项目', icon: Folder },
  { key: 'folder_count', label: '目录', icon: FolderOpened },
  { key: 'api_count', label: '接口资产', icon: Connection },
  { key: 'test_case_count', label: '管理用例', icon: Document },
  { key: 'api_test_case_count', label: '接口执行用例', icon: VideoPlay },
  { key: 'requirement_count', label: '需求', icon: Document },
]
const legacyEvaluations = computed(() => legacyEvaluationSummary(snapshot.value?.evaluations))
const evaluationCards = computed(() => dashboardEvaluationCards(snapshot.value?.evaluations).map(item => ({ ...item, icon: { agent: Cpu, skill: MagicStick, cli: Monitor }[item.type] })))
function openEvaluation(item) {
  router.push(item.isWorkspace ? skillWorkbenchLocation(projectId.value) : { name: item.route })
}
const sourceLabel = (source) =>
  source === 'automation' ? '自动化任务' : '接口用例'
function openProject(project, name = 'ProjectDetail') {
  if (project)
    router.push({
      name,
      params: { projectId: project.id },
      query: { projectName: project.name },
    })
}
function openExecutionModule() {
  const item = selectedExecution.value
  openProject(
    { id: item.project_id, name: item.project_name },
    item.source === 'automation' ? 'AutomationManagement' : 'ProjectDetail',
  )
}
function exportSnapshot() {
  if (!snapshot.value) return
  const url = URL.createObjectURL(
    new Blob([dashboardCsv(snapshot.value)], {
      type: 'text/csv;charset=utf-8;',
    }),
  )
  const link = document.createElement('a')
  link.href = url
  link.download = `ATP-质量看板-${snapshot.value.filters.end_date}.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
</script>
