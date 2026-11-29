import { describe, expect, it } from 'vitest'
import { comparisonText, dashboardCsv, dashboardEvaluationCards, duration, legacyEvaluationSummary, number, percent } from './dashboard'
import { distributionOption, trendOption } from './dashboardCharts'

// Read the generated CSV as a spreadsheet would, including quoted newlines.
function parseCsv(csv) {
  const rows = [], row = []
  let field = '', quoted = false
  csv = csv.replace(/^\uFEFF/, '')
  for (let i = 0; i < csv.length; i++) {
    const char = csv[i]
    if (char === '"') {
      if (quoted && csv[i + 1] === '"') { field += '"'; i++ } else quoted = !quoted
    } else if (char === ',' && !quoted) {
      row.push(field); field = ''
    } else if (char === '\r' && csv[i + 1] === '\n' && !quoted) {
      row.push(field); rows.push([...row]); row.length = 0; field = ''; i++
    } else field += char
  }
  row.push(field); rows.push(row)
  return rows
}

function sectionRows(rows, heading) {
  const index = rows.findIndex(row => row[0] === heading)
  expect(index).toBeGreaterThanOrEqual(0)
  const body = []
  for (const row of rows.slice(index + 1)) {
    if (row.every(cell => cell === '')) break
    body.push(row)
  }
  return body
}

function snapshot() {
  return {
    filters: { start_date: '2026-10-07', end_date: '2026-11-05', project_id: 1 },
    projects: [{ id: 1, name: '=SUM(1,2)' }], updated_at: '2026-11-05T02:00:00Z',
    stats: { project_count: 1, api_count: 3, execution_count: 0, pass_rate: null, avg_duration: null, api_coverage: 0 },
    execution_trend: [{ date: '2026-11-05', total: 0, passed: 0, failed: 0, error: 0, skipped: 0, pass_rate: null }],
    project_health: [{ name: '订单,"支付"\n项目', api_count: 3, test_case_count: 2, execution_count: 0, pass_rate: null, open_bug_count: 1, api_coverage: 0 }],
    recent_executions: [{ name: '  @SUM(A1)', project_name: '+项目', source: 'test_case', status: 'failed', total: 1, duration: 0, created_at: '2026-11-05T02:00:00Z' }],
  }
}

describe('dashboard metric semantics', () => {
  it('distinguishes absent samples from actual zero rates, counts and durations', () => {
    expect(percent(null)).toBe('—')
    expect(percent(undefined)).toBe('—')
    expect(percent(0)).toBe('0.0%')
    expect(duration(null)).toBe('—')
    expect(duration(0)).toBe('0.00s')
    expect(number(null)).toBe('—')
    expect(number(0)).toBe('0')
    expect(comparisonText({ delta: null }, 'rate')).toEqual({ text: '暂无可比数据', tone: 'neutral' })
  })

  it('compares rates in percentage points and treats shorter durations as improvements', () => {
    expect(comparisonText({ delta: 2.5 }, 'rate')).toEqual({ text: '较上期 +2.5 个百分点', tone: 'good' })
    expect(comparisonText({ delta: -0.5 }, 'duration')).toEqual({ text: '较上期 -0.50s', tone: 'good' })
    expect(comparisonText({ delta: 0 }, 'duration')).toEqual({ text: '与上期持平', tone: 'neutral' })
    expect(comparisonText({ delta: 3, change_percent: null })).toEqual({ text: '较上期 +3 次', tone: 'neutral' })
  })

  it('preserves missing daily rates as chart gaps and excludes empty pie slices', () => {
    const option = trendOption([{ date: '2026-11-05', total: 0, passed: 0, failed: 0, error: 0, skipped: 0, unknown: 0, pass_rate: null }])
    const rate = option.series.find(series => series.name === '通过率')
    expect(rate.data).toEqual([null])
    expect(rate.connectNulls).toBe(false)
    expect(rate.tooltip.valueFormatter(null)).toBe('无样本')
    const distribution = distributionOption([{ status: 'passed', count: 0 }, { status: 'error', count: 2 }])
    expect(distribution.series[0].data.map(item => ({ name: item.name, value: item.value }))).toEqual([{ name: '错误', value: 2 }])
    expect(distributionOption([]).series[0].data).toEqual([])
  })

  it('accounts for skipped and unknown steps so each stacked daily bar equals the aggregate total', () => {
    const items = [
      { date: '2026-11-03', total: 12, passed: 6, failed: 2, error: 1, skipped: 2, unknown: 1, pass_rate: 50 },
      { date: '2026-11-04', total: 5, passed: 0, failed: 0, error: 0, skipped: 5, unknown: 0, pass_rate: 0 },
      { date: '2026-11-05', total: 0, passed: 0, failed: 0, error: 0, skipped: 0, unknown: 0, pass_rate: null },
    ]
    const option = trendOption(items)
    const bars = option.series.filter(series => series.type === 'bar')
    expect(bars).toHaveLength(3)
    expect(bars.find(series => series.name === '跳过 / 其他').data).toEqual([3, 5, 0])
    items.forEach((item, index) => {
      expect(bars.reduce((total, series) => total + series.data[index], 0)).toBe(item.total)
    })
    expect(option.series.find(series => series.name === '通过率').data).toEqual([50, 0, null])
  })
})

describe('dashboard CSV export', () => {
  it('quotes commas, quotes and newlines without shifting columns or losing data', () => {
    const csv = dashboardCsv(snapshot())
    expect(csv.startsWith('\uFEFF')).toBe(true)
    const rows = parseCsv(csv)
    const project = rows.find(row => row[0] === '订单,"支付"\n项目')
    expect(project).toEqual(['订单,"支付"\n项目', '3', '2', '0', '', '1', '0'])
    const trend = rows.find(row => row[0] === '2026-11-05')
    expect(trend).toEqual(['2026-11-05', '0', '0', '0', '0', '0', ''])
    expect(rows.find(row => row[0] === '通过率(%)')).toEqual(['通过率(%)', ''])
    expect(rows.find(row => row[0] === '统计范围')).toEqual(['统计范围', "'=SUM(1,2)"])
  })

  it.each(['=HYPERLINK("https://example.com")', '+SUM(A1)', '-1+2', '@SUM(A1)', '\t=SUM(A1)', '\r+SUM(A1)'])(
    'exports formula-looking names as plain text: %s', name => {
      const data = snapshot()
      data.projects[0].name = name
      data.project_health[0].name = name
      const rows = parseCsv(dashboardCsv(data))
      expect(rows.find(row => row[0] === '统计范围')[1]).toBe(`'${name}`)
      expect(rows.some(row => row[0] === `'${name}` && row.length === 7)).toBe(true)
      expect(rows.find(row => row[0] === "'  @SUM(A1)")[1]).toBe("'+项目")
    }
  )

  it('exports an empty real snapshot without inventing recent records', () => {
    const data = snapshot()
    data.filters.project_id = null
    data.projects = []
    data.execution_trend = []
    data.project_health = []
    data.recent_executions = []
    const rows = parseCsv(dashboardCsv(data))
    expect(rows.find(row => row[0] === '统计范围')).toEqual(['统计范围', '可访问项目'])
    expect(sectionRows(rows, '最近执行（最多8条）')).toEqual([])
  })

  it('exports real automation counts separately from step counts and preserves current running jobs', () => {
    const data = snapshot()
    data.stats.execution_count = 12
    data.automation = { task_count: 7, enabled_count: 4, execution_count: 2, running_count: 1 }
    const rows = parseCsv(dashboardCsv(data))
    expect(rows.find(row => row[0] === '执行步骤数')).toEqual(['执行步骤数', '12'])
    expect(sectionRows(rows, '自动化任务')).toEqual([['7', '4', '2', '1']])
    const recent = sectionRows(rows, '最近执行（最多8条）')
    expect(recent).toEqual([["'  @SUM(A1)", "'+项目", 'test_case', 'failed', '1', '0', '2026-11-05T02:00:00Z']])
  })

  it('exports current-user Agent/CLI checks independently of project scope and never exports legacy Skill rows', () => {
    const data = snapshot()
    data.evaluations = {
      scope: 'current_user_agent_cli', total: 4, pass_rate: 52.94, check_count: 17,
      by_type: [
        { type: 'skill', total: 3, completed: 2, running: 1, pending: 0, failed: 0 },
        { type: 'agent', total: 4, completed: 1, running: 0, pending: 2, failed: 1 },
        { type: 'cli', total: 0, completed: 0, running: 0, pending: 0, failed: 0 },
      ],
    }
    const rows = parseCsv(dashboardCsv(data))
    const evaluationRows = sectionRows(rows, '个人 Agent/CLI 测评（独立于项目筛选，不含 Skill）')
    expect(evaluationRows.slice(0, 2)).toEqual([
      ['agent', '4', '1', '0', '2', '1'],
      ['cli', '0', '0', '0', '0', '0'],
    ])
    expect(rows.some(row => row[0] === 'skill')).toBe(false)
    expect(rows.find(row => row[0] === 'Agent/CLI 测评断言通过率(%)')).toEqual(['Agent/CLI 测评断言通过率(%)', '52.94', '断言数', '17'])
    expect(rows.find(row => row[0] === '通过率(%)')).toEqual(['通过率(%)', ''])
    data.filters.project_id = null
    expect(sectionRows(parseCsv(dashboardCsv(data)), '个人 Agent/CLI 测评（独立于项目筛选，不含 Skill）')).toEqual(evaluationRows)
  })

  it('does not relabel an older mixed Skill aggregate as new Skill results or Agent/CLI assertion rates', () => {
    const data = snapshot()
    data.evaluations = { scope: 'current_user', total: 103, completed: 101, pass_rate: 99.8, check_count: 900,
      by_type: [{ type: 'skill', total: 100, completed: 100, running: 0, pending: 0, failed: 0 }, { type: 'agent', total: 3, completed: 1, running: 0, pending: 1, failed: 1 }] }
    const summary = legacyEvaluationSummary(data.evaluations)
    expect(summary).toMatchObject({ total: 3, completed: 1, pass_rate: null, check_count: null })
    const skillCard = dashboardEvaluationCards(data.evaluations).find(item => item.type === 'skill')
    expect(skillCard).toMatchObject({ route: 'SkillEvaluation', isWorkspace: true })
    expect(skillCard).not.toHaveProperty('total')
    expect(skillCard).not.toHaveProperty('completed')
    const rows = parseCsv(dashboardCsv(data))
    expect(rows.find(row => row[0] === 'Agent/CLI 测评断言通过率(%)')).toEqual(['Agent/CLI 测评断言通过率(%)', '', '断言数', ''])
    expect(rows.some(row => row[0] === 'skill')).toBe(false)
  })

  it('exports defect and case status distributions without merging their labels or counts', () => {
    const data = snapshot()
    data.bug_distribution = [{ status: 'open', count: 4 }, { status: 'resolved', count: 2 }, { status: 'reopened', count: 1 }]
    data.case_distribution = [{ status: '草稿', count: 3 }, { status: '已评审', count: 5 }, { status: '已废弃', count: 0 }]
    const rows = parseCsv(dashboardCsv(data))
    expect(sectionRows(rows, '缺陷状态')).toEqual([['待处理', '4'], ['已解决', '2'], ['重新打开', '1']])
    expect(sectionRows(rows, '管理用例状态')).toEqual([['草稿', '3'], ['已评审', '5'], ['已废弃', '0']])
  })
})
