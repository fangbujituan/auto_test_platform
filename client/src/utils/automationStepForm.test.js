import { describe, expect, it } from 'vitest'
import { AUTOMATION_STEP_GROUPS, createStepDraft, parseAutomationCurl, parseForeachItems, parseStepJson, parseStepNumber, validateStepDraft } from './automationStepForm'

describe('automation step form', () => {
  it('offers all thirteen requested kinds without a debugging-case import', () => {
    const kinds = AUTOMATION_STEP_GROUPS.flatMap(group => group.items.map(item => item.kind))
    expect(kinds).toEqual(['api', 'case', 'http', 'curl', 'group', 'if', 'foreach', 'for', 'script', 'database', 'wait', 'scenario-import', 'scenario'])
  })
  it('keeps typed configuration and independent script drafts when editing', () => {
    const original = { step_type: 'http', name: '请求', config: { request: { method: 'POST', url: '/api', body: { id: 1 }, timeout: 9, pre_script: { language: 'python', code: 'ctx.log("hello")' } } } }
    const draft = createStepDraft('http', original)
    expect(draft.config.request.body_provided).toBe(true)
    expect(draft.config.request.pre_script).toEqual(original.config.request.pre_script)
    draft.config.request.body.id = 2
    expect(original.config.request.body.id).toBe(1)
  })
  it('rejects malformed JSON rather than silently keeping the previous value', () => {
    expect(() => parseStepJson('{broken', '请求头', 'object')).toThrow('请求头必须是有效 JSON')
    expect(() => parseStepJson('[]', '请求头', 'object')).toThrow('JSON 对象')
    expect(parseStepJson('false', '请求体')).toBe(false)
  })
  it('accepts bare references as JSON values while preserving the existing transport shape', () => {
    expect(parseStepJson('{"id":{{user_id}},"items":[{{payload}},false]}', '请求体')).toEqual({ id: '{{user_id}}', items: ['{{payload}}', false] })
    expect(parseStepJson('{{payload}}', '请求体')).toBe('{{payload}}')
    expect(parseStepJson('{"Authorization":"Bearer {{token}}"}', '请求头', 'object')).toEqual({ Authorization: 'Bearer {{token}}' })
    expect(parseStepJson('{"order_id":{{order_id}}}', 'SQL 参数', 'object')).toEqual({ order_id: '{{order_id}}' })
    expect(parseStepJson('[{"name":"selected","default":{{fallback}}}]', '变量提取', 'array')).toEqual([{ name: 'selected', default: '{{fallback}}' }])
    expect(parseForeachItems('[{{first}}, {"id":{{order_id}}}]')).toEqual(['{{first}}', { id: '{{order_id}}' }])
  })
  it('still requires nonempty JSON and the requested outer object or array shape', () => {
    for (const text of ['', '  \n ', '{"id":{{value}},}', '{{key}}:1']) {
      expect(() => parseStepJson(text, '请求体')).toThrow('请求体必须是有效 JSON')
    }
    expect(() => parseStepJson('{{headers}}', '请求头', 'object')).toThrow('JSON 对象')
    expect(() => parseStepJson('{{rules}}', '变量提取', 'array')).toThrow('JSON 数组')
  })
  it('converts curl without duplicating URL parameters or inventing a GET body', () => {
    const request = parseAutomationCurl("curl 'https://example.test/api?tag=a&tag=b'")
    expect(request.url).toBe('https://example.test/api?tag=a&tag=b')
    expect(request.params).toEqual({})
    expect(request.body_provided).toBe(false)
    expect(request.body).toBeNull()
  })
  it('preserves curl raw request bytes as text and rejects local file references', () => {
    const request = parseAutomationCurl("curl -X POST 'https://example.test/api' --data-raw 'hello world'")
    expect(request.body_type).toBe('raw'); expect(request.body).toBe('hello world'); expect(request.body_provided).toBe(true)
    expect(() => parseAutomationCurl("curl 'https://example.test' -d @secret.json")).toThrow('文件内容')
    expect(() => parseAutomationCurl('curl -I')).toThrow('没有识别')
  })
  it('accepts a typed array or variable for foreach and rejects ambiguous data', () => {
    expect(parseForeachItems('[1, false, {"id": 2}]')).toEqual([1, false, { id: 2 }])
    expect(parseForeachItems('{{ items }}')).toBe('{{items}}')
    expect(parseForeachItems('{{items.name}}')).toBe('{{items.name}}')
    expect(parseForeachItems('{{ item-list }}')).toBe('{{item-list}}')
    expect(() => parseForeachItems('{{items[0]}}')).toThrow()
    expect(() => parseForeachItems('items')).toThrow()
    expect(() => parseForeachItems('{}')).toThrow('JSON 数组')
    const draft = createStepDraft('foreach'); draft.config.index_variable = 'item'
    expect(() => validateStepDraft(draft)).toThrow('不能相同')
  })
  it('requires meaningful numeric values and an existing database connection', () => {
    const loop = createStepDraft('for'); loop.config.count = 1.5
    expect(() => validateStepDraft(loop)).toThrow('非负整数')
    const wait = createStepDraft('wait'); wait.config.seconds = -1
    expect(() => validateStepDraft(wait)).toThrow('非负数')
    const database = createStepDraft('database'); database.config = { connection_id: 'db-main', sql: 'SELECT 1', params: {}, output_variable: 'rows' }
    expect(() => validateStepDraft(database)).toThrow('可用的数据库连接')
    expect(() => validateStepDraft(database, [{ id: 'db-main', enabled: false }])).toThrow()
    expect(validateStepDraft(database, [{ id: 'db-main', name: '测试库' }]).config).toEqual(database.config)
  })
  it('matches engine loop, wait and variable-name boundaries', () => {
    const loop = createStepDraft('for'); loop.config.count = 1000
    expect(validateStepDraft(loop).config.count).toBe(1000)
    loop.config.count = 1001; expect(() => validateStepDraft(loop)).toThrow('1000')
    loop.config.count = 1; loop.config.index_variable = '_index'; expect(() => validateStepDraft(loop)).toThrow('字母开头')
    const wait = createStepDraft('wait'); wait.config.seconds = 300
    expect(validateStepDraft(wait).config.seconds).toBe(300)
    wait.config.seconds = 300.01; expect(() => validateStepDraft(wait)).toThrow('300')
  })
  it('parses dynamic numeric controls without turning an empty field into zero', () => {
    expect(parseStepNumber('0', '次数')).toBe(0)
    expect(parseStepNumber('2.5', '时间')).toBe(2.5)
    expect(parseStepNumber('{{ count }}', '次数')).toBe('{{count}}')
    expect(parseStepNumber('{{ wait.seconds }}', '时间')).toBe('{{wait.seconds}}')
    expect(() => parseStepNumber('', '次数')).toThrow('数字')
    expect(() => parseStepNumber('3x', '次数')).toThrow('数字')
    const loop = createStepDraft('for'); loop.config.count = '{{ count }}'
    expect(validateStepDraft(loop).config.count).toBe('{{count}}')
    expect(loop.config.count).toBe('{{ count }}')
  })
  it('keeps source references untouched when renaming and validates scenario ids', () => {
    const source = createStepDraft('case', { step_type: 'case', name: '旧名称', config: { existing: true } })
    expect(createStepDraft('api', { ref: { name: '旧接口名称' } }).name).toBe('旧接口名称')
    source.name = '  新名称  '
    expect(validateStepDraft(source)).toEqual({ step_type: 'case', name: '新名称', config: { existing: true } })
    const scenario = createStepDraft('scenario'); expect(() => validateStepDraft(scenario)).toThrow('正整数')
    scenario.config.task_id = 12; expect(validateStepDraft(scenario).config.task_id).toBe(12)
  })
})
