// @vitest-environment jsdom
import { createApp, defineComponent, h } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { installComponents, settle } from '../components/skill-evaluation/testMount'
const mocks = vi.hoisted(() => ({ upload: vi.fn(), policy: vi.fn(), compare: vi.fn(), message: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }))
vi.mock('../api/toolbox', () => ({ compareExcelDB: mocks.compare, generateTestCases: vi.fn(), crackHash: vi.fn() }))
vi.mock('../api/files', () => ({ uploadFile: mocks.upload, getFilePolicy: mocks.policy }))
vi.mock('element-plus', () => ({ ElMessage: mocks.message }))
vi.mock('../components/AppHeader.vue', () => ({ default: { render: () => null } }))
vi.mock('../components/StrToStrTool.vue', () => ({ default: { render: () => null } }))
import Toolbox from './Toolbox.vue'
const pages = []
const click = (page, text) => { const button = Array.from(page.container.querySelectorAll('button')).find(button => button.textContent.trim() === text); expect(button).toBeTruthy(); button.click() }
function choose(page, name = 'rows.xlsx') { const input = page.container.querySelector('input[type=file]'); Object.defineProperty(input, 'files', { configurable: true, value: [new File(['excel'], name)] }); input.dispatchEvent(new Event('change')) }
async function mount() {
  const app = createApp(Toolbox); installComponents(app)
  app.component('ElUpload', defineComponent({ props: ['onChange', 'onRemove', 'disabled'], setup(props, { slots, expose }) { expose({ clearFiles() {} }); return () => h('div', [h('input', { type: 'file', disabled: props.disabled, onChange: event => props.onChange({ raw: event.target.files[0] }) }), slots.tip?.()]) } }))
  const container = document.createElement('div'); document.body.append(container); app.mount(container)
  const page = { container, dispose() { app.unmount(); container.remove() } }; pages.push(page)
  Array.from(container.querySelectorAll('.tool-card')).find(card => card.textContent.includes('Excel数据库比对')).click(); await settle()
  click(page, '加载示例'); choose(page); await settle(); return page
}
beforeEach(() => {
  mocks.policy.mockReset().mockResolvedValue({ data: { permissions: { read: true, upload: true }, purposes: { excel_compare: { extensions: ['xls', 'xlsx'], maxBytes: 50 * 1024 * 1024 } } } })
  mocks.upload.mockReset().mockResolvedValue({ data: { id: 'excel-file' } })
  mocks.compare.mockReset().mockResolvedValue({ data: { report: { summary: { total_excel_rows: 1, total_db_rows: 1, matched_count: 1, mismatched_count: 0, excel_only_count: 0, db_only_count: 0, match_rate: 100 }, details: [] } } })
})
afterEach(() => pages.splice(0).forEach(page => page.dispose()))

describe('Excel comparison using unified files', () => {
  it('uploads privately then compares with canonical JSON and reads the report', async () => {
    const page = await mount(); click(page, '开始比对'); await settle()
    expect(mocks.upload.mock.lastCall[1]).toMatchObject({ purpose: 'excel_compare', projectId: undefined, signal: expect.any(AbortSignal) })
    expect(mocks.compare.mock.lastCall[0]).toMatchObject({ fileId: 'excel-file', sql: expect.stringContaining('SELECT id'), mappings: expect.any(Array), sheet_name: '' })
    expect(mocks.compare.mock.lastCall[0]).not.toBeInstanceOf(FormData)
    expect(page.container.textContent).toContain('比对完成')
  })
  it('keeps the uploaded file for comparison retries and replaces it when selection changes', async () => {
    mocks.compare.mockRejectedValue(new Error('数据库连接失败'))
    const page = await mount(); click(page, '开始比对'); await settle(); expect(page.container.textContent).toContain('数据库连接失败')
    click(page, '开始比对'); await settle(); expect(mocks.upload).toHaveBeenCalledTimes(1); expect(mocks.compare).toHaveBeenCalledTimes(2)
    choose(page, 'replacement.xlsx'); await settle(); click(page, '开始比对'); await settle(); expect(mocks.upload).toHaveBeenCalledTimes(2)
  })
  it('does not submit SQL when file upload fails', async () => {
    mocks.upload.mockRejectedValue(new Error('文件格式不合法'))
    const page = await mount(); click(page, '开始比对'); await settle(); expect(mocks.compare).not.toHaveBeenCalled(); expect(page.container.textContent).toContain('文件格式不合法')
  })
  it('cancels a pending upload and discards its late result', async () => {
    let resolveUpload; mocks.upload.mockImplementation(() => new Promise(resolve => { resolveUpload = resolve }))
    const page = await mount(); click(page, '开始比对'); await settle(); const signal = mocks.upload.mock.lastCall[1].signal
    click(page, '取消操作'); expect(signal.aborted).toBe(true); resolveUpload({ data: { id: 'late-file' } }); await settle(); expect(mocks.compare).not.toHaveBeenCalled()
  })
  it('reset cancels business requests and clears the file cache', async () => {
    let resolveCompare; mocks.compare.mockImplementation(() => new Promise(resolve => { resolveCompare = resolve }))
    const page = await mount(); click(page, '开始比对'); await settle(); const signal = mocks.compare.mock.lastCall[1]
    click(page, '重置'); expect(signal.aborted).toBe(true); resolveCompare({ data: { report: {} } }); await settle()
    expect(page.container.textContent).not.toContain('比对完成')
    click(page, '加载示例'); choose(page); await settle(); click(page, '开始比对'); await settle(); expect(mocks.upload).toHaveBeenCalledTimes(2)
  })
})
