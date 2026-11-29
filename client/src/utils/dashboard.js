export const statusMeta = {
  passed: { label: '通过', color: '#20a781', tone: 'success' },
  failed: { label: '失败', color: '#f06b76', tone: 'danger' },
  error: { label: '错误', color: '#f3a54b', tone: 'warning' },
  skipped: { label: '跳过', color: '#a6b0c3', tone: 'info' },
  running: { label: '执行中', color: '#5b72ee', tone: 'primary' },
  pending: { label: '待执行', color: '#99a4b8', tone: 'info' },
  cancelled: { label: '已取消', color: '#99a4b8', tone: 'info' },
  unknown: { label: '未知', color: '#99a4b8', tone: 'info' },
}
export const bugLabels = {
  open: '待处理',
  in_progress: '处理中',
  resolved: '已解决',
  closed: '已关闭',
  reopened: '重新打开',
  on_hold: '暂挂',
  invalid: '无效',
  deferred: '延后修复',
  terminated: '已终止',
}
export const number = (value) =>
  value == null ? '—' : Number(value).toLocaleString('zh-CN')
export const percent = (value) =>
  value == null ? '—' : `${Number(value).toFixed(1)}%`
export const duration = (value) =>
  value == null ? '—' : `${Number(value).toFixed(2)}s`
export function comparisonText(item, kind = 'count') {
  if (item?.delta == null) return { text: '暂无可比数据', tone: 'neutral' }
  if (item.delta === 0) return { text: '与上期持平', tone: 'neutral' }
  const sign = item.delta > 0 ? '+' : ''
  const delta =
    kind === 'rate'
      ? `${sign}${item.delta.toFixed(1)} 个百分点`
      : kind === 'duration'
        ? `${sign}${item.delta.toFixed(2)}s`
        : item.change_percent == null
          ? `${sign}${number(item.delta)} 次`
          : `${sign}${item.change_percent.toFixed(1)}%`
  const better = kind === 'duration' ? item.delta < 0 : item.delta > 0
  return {
    text: `较上期 ${delta}`,
    tone: kind === 'count' ? 'neutral' : better ? 'good' : 'bad',
  }
}

/** The legacy personal evaluator is an Agent/CLI source, never a Skill release source. */
export function legacyEvaluationSummary(evaluations) {
  const byType = evaluations ? ['agent', 'cli'].map(type => {
    const source = evaluations.by_type?.find(item => item.type === type)
    return { type, ...Object.fromEntries(['total', 'completed', 'running', 'pending', 'failed'].map(key => [key, source?.[key] ?? 0])) }
  }) : []
  return {
    by_type: byType,
    ...Object.fromEntries(['total', 'completed', 'running', 'pending', 'failed'].map(key => [key, evaluations ? byType.reduce((sum, item) => sum + item[key], 0) : null])),
    // Older responses may contain Skill checks in the aggregate. Never subtract guessed denominators.
    pass_rate: evaluations?.scope === 'current_user_agent_cli' ? evaluations.pass_rate : null,
    check_count: evaluations?.scope === 'current_user_agent_cli' ? evaluations.check_count : null,
  }
}

export function dashboardEvaluationCards(evaluations) {
  const summary = legacyEvaluationSummary(evaluations)
  return [
    { type: 'agent', label: 'Agent 测评', route: 'AgentEvaluation', ...summary.by_type.find(item => item.type === 'agent') },
    { type: 'skill', label: 'Skill 测评', route: 'SkillEvaluation', isWorkspace: true },
    { type: 'cli', label: 'CLI 测评', route: 'CliEvaluation', ...summary.by_type.find(item => item.type === 'cli') },
  ]
}

/** CSV 文本始终按文本导出，避免项目名等字段被表格软件当作公式。 */
export function dashboardCsv(data) {
  const evaluations = legacyEvaluationSummary(data.evaluations)
  const cell = (value) => {
    let text = value == null ? '' : String(value)
    if (/^[\s]*[=+\-@]/.test(text)) text = `'${text}`
    return `"${text.replaceAll('"', '""')}"`
  }
  const rows = [
    [
      'ATP 指标看板',
      '开始日期',
      data.filters.start_date,
      '结束日期',
      data.filters.end_date,
    ],
    [
      '统计范围',
      data.filters.project_id
        ? data.projects.find((p) => p.id === data.filters.project_id)?.name
        : '可访问项目',
    ],
    ['更新时间', data.updated_at],
    [],
    ['概览指标', '值'],
    ...Object.entries({
      项目数: data.stats.project_count,
      目录数: data.stats.folder_count,
      接口数: data.stats.api_count,
      管理用例数: data.stats.test_case_count,
      接口执行用例数: data.stats.api_test_case_count,
      自动化任务数: data.stats.automation_count,
      需求数: data.stats.requirement_count,
      待处理缺陷数: data.stats.open_bug_count,
      高优先级待处理缺陷数: data.stats.critical_bug_count,
      执行步骤数: data.stats.execution_count,
      '通过率(%)': data.stats.pass_rate,
      '平均耗时(s)': data.stats.avg_duration,
      '接口绑定覆盖率(%)': data.stats.api_coverage,
    }),
    [],
    ['日期', '执行步骤数', '通过', '失败', '错误', '跳过', '通过率(%)'],
    ...(data.execution_trend || []).map((item) => [
      item.date,
      item.total,
      item.passed,
      item.failed,
      item.error,
      item.skipped,
      item.pass_rate,
    ]),
    [],
    [
      '项目',
      '接口数',
      '用例数',
      '执行步骤数',
      '通过率(%)',
      '待处理缺陷',
      '接口覆盖率(%)',
    ],
    ...(data.project_health || []).map((item) => [
      item.name,
      item.api_count,
      item.test_case_count,
      item.execution_count,
      item.pass_rate,
      item.open_bug_count,
      item.api_coverage,
    ]),
    [],
    [
      '最近执行（最多8条）',
      '项目',
      '来源',
      '状态',
      '步骤数',
      '耗时(s)',
      '执行时间',
    ],
    ...(data.recent_executions || []).map((item) => [
      item.name,
      item.project_name,
      item.source,
      item.status,
      item.total,
      item.duration,
      item.created_at,
    ]),
    [],
    ['缺陷状态', '数量'],
    ...(data.bug_distribution || []).map((item) => [
      bugLabels[item.status] || item.status,
      item.count,
    ]),
    [],
    ['管理用例状态', '数量'],
    ...(data.case_distribution || []).map((item) => [item.status, item.count]),
    [],
    ['自动化任务', '启用任务', '时间内执行批次', '当前运行中'],
    [
      data.automation?.task_count,
      data.automation?.enabled_count,
      data.automation?.execution_count,
      data.automation?.running_count,
    ],
    [],
    [
      '个人 Agent/CLI 测评（独立于项目筛选，不含 Skill）',
      '测评数',
      '已完成',
      '执行中',
      '待执行',
      '失败',
    ],
    ...evaluations.by_type.map((item) => [
      item.type,
      item.total,
      item.completed,
      item.running,
      item.pending,
      item.failed,
    ]),
    [
      'Agent/CLI 测评断言通过率(%)',
      evaluations.pass_rate,
      '断言数',
      evaluations.check_count,
    ],
    ['Skill 测评', '请在项目 Skill 测评工作台查看；旧个人 Skill 记录不计入本报表'],
  ]
  return '\uFEFF' + rows.map((row) => row.map(cell).join(',')).join('\r\n')
}
