// @vitest-environment jsdom
import { createApp, h } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { settle } from '../components/skill-evaluation/testMount'
const mocks = vi.hoisted(() => ({ projects: vi.fn(), api: Object.fromEntries(['getFiles', 'getFilePolicy', 'uploadFile', 'trashFile', 'restoreFile', 'downloadFile', 'saveFileBlob'].map(name => [name, vi.fn()])) }))
vi.mock('../api/project', () => ({ getProjects: mocks.projects }))
vi.mock('../api/files', () => mocks.api)
vi.mock('../components/MainLayout.vue', () => ({ default: { setup: (_, { slots }) => () => h('div', slots.default?.()) } }))
import Files from './Files.vue'
const pages = []
const policy = { permissions: { read: true, upload: true }, purposes: { attachment: { maxBytes: 1024, extensions: ['txt', 'zip'] } } }
const entry = (id = 'file-1', extra = {}) => ({ id, name: `${id}.txt`, size: 12, purpose: 'attachment', referenceCount: 0, createdAt: '2026-11-29T10:00:00Z', ...extra })
const click = (page, text) => { const button = Array.from(page.container.querySelectorAll(['下载', '删除', '恢复'].includes(text) ? '.el-table__body-wrapper button' : 'button')).find(button => button.textContent.trim() === text); expect(button).toBeTruthy(); button.click() }
function choose(page, name = 'test.txt', content = 'content') { const input = page.container.querySelector('input[type=file]'); Object.defineProperty(input, 'files', { configurable: true, value: [new File([content], name)] }); input.dispatchEvent(new Event('change')) }
async function mount(path = '/files') {
  const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/files', name: 'Files', component: Files }] }); await router.push(path); await router.isReady()
  const app = createApp(Files); app.use(router); app.use(ElementPlus)
  const container = document.createElement('div'); document.body.append(container); const errors = []; app.config.errorHandler = error => errors.push(error)
  app.mount(container); const page = { container, router, errors, dispose() { app.unmount(); container.remove() } }; pages.push(page); await settle(); return page
}
beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  window.matchMedia = vi.fn(() => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  Object.values(mocks.api).forEach(mock => mock.mockReset().mockResolvedValue({ data: {} }))
  mocks.projects.mockReset().mockResolvedValue({ data: [{ id: 1, name: '项目 A' }, { id: 2, name: '项目 B' }] })
  mocks.api.getFilePolicy.mockResolvedValue({ data: policy }); mocks.api.getFiles.mockResolvedValue({ data: [entry()], total: 1 }); mocks.api.uploadFile.mockResolvedValue({ data: entry('uploaded') })
})
afterEach(() => { pages.splice(0).forEach(page => page.dispose()); vi.unstubAllGlobals(); document.body.innerHTML = '' })

describe('file center with real Element Plus rendering', () => {
  it('loads personal files with policy limits and no project identifier', async () => {
    const page = await mount()
    expect(mocks.api.getFilePolicy).toHaveBeenCalledWith(undefined, expect.any(AbortSignal))
    expect(mocks.api.getFiles).toHaveBeenCalledWith(undefined, { status: 'ready', page: 1, page_size: 30 }, expect.any(AbortSignal))
    expect(page.container.textContent).toContain('file-1.txt'); expect(page.container.textContent).toContain('1.0 KiB'); expect(page.errors).toEqual([])
  })
  it('never queries an inaccessible project and disables upload when policy denies it', async () => {
    const invalid = await mount('/files?project_id=999'); expect(invalid.container.textContent).toContain('项目不存在或无访问权限'); expect(mocks.api.getFiles).not.toHaveBeenCalled()
    mocks.api.getFilePolicy.mockResolvedValue({ data: { ...policy, permissions: { read: true, upload: false } } })
    const readOnly = await mount(); expect(readOnly.container.querySelector('input[type=file]').disabled).toBe(true); expect(readOnly.container.textContent).toContain('没有上传权限')
  })
  it('downloads through the authenticated API and prevents deleting referenced files', async () => {
    mocks.api.getFiles.mockResolvedValue({ data: [entry('bound', { referenceCount: 1 })], total: 1 })
    const blob = new Blob(['content']); mocks.api.downloadFile.mockResolvedValue(blob)
    const page = await mount(); click(page, '下载'); await settle()
    expect(mocks.api.downloadFile).toHaveBeenCalledWith('bound', expect.any(AbortSignal)); expect(mocks.api.saveFileBlob).toHaveBeenCalledWith(blob, 'bound.txt')
    const remove = Array.from(page.container.querySelectorAll('.el-table__body-wrapper button')).find(button => button.textContent.trim() === '删除'); expect(remove.disabled).toBe(true); remove.click(); expect(mocks.api.trashFile).not.toHaveBeenCalled()
  })
  it('paginates, soft deletes and restores through the recycle bin', async () => {
    mocks.api.getFiles.mockResolvedValue({ data: [entry()], total: 31 })
    const page = await mount(); page.container.querySelector('.btn-next').click(); await settle()
    expect(mocks.api.getFiles.mock.lastCall[1].page).toBe(2)
    click(page, '删除'); await settle(); expect(mocks.api.trashFile).toHaveBeenCalledWith('file-1', expect.any(AbortSignal))
    const recycle = Array.from(page.container.querySelectorAll('.el-radio-button')).find(button => button.textContent.includes('回收站')); recycle.querySelector('input').click(); await settle()
    expect(mocks.api.getFiles.mock.lastCall[1]).toMatchObject({ status: 'trashed', page: 1 })
    click(page, '恢复'); await settle(); expect(mocks.api.restoreFile).toHaveBeenCalledWith('file-1', expect.any(AbortSignal))
  })
  it('validates policy before upload, reports failures, and uploads in the selected scope', async () => {
    const page = await mount('/files?project_id=1'); choose(page, 'too-large.txt', 'a'.repeat(1025)); await settle(); click(page, '上传'); await settle()
    expect(mocks.api.uploadFile).not.toHaveBeenCalled(); expect(page.container.textContent).toContain('文件不能超过')
    choose(page); await settle(); mocks.api.uploadFile.mockRejectedValueOnce(new Error('存储暂不可用')); click(page, '上传'); await settle(); expect(page.container.textContent).toContain('存储暂不可用')
    click(page, '上传'); await settle(); expect(mocks.api.uploadFile.mock.lastCall[1]).toMatchObject({ purpose: 'attachment', projectId: '1', signal: expect.any(AbortSignal), onUploadProgress: expect.any(Function) })
    expect(page.container.querySelector('input[type=file]').value).toBe('')
  })
  it('aborts scope operations and ignores late rows and uploads from the prior project', async () => {
    let resolveRows, resolveUpload
    mocks.api.getFiles.mockImplementation(project => project === '1' ? new Promise(resolve => { resolveRows = resolve }) : Promise.resolve({ data: [entry('B')], total: 1 }))
    mocks.api.uploadFile.mockImplementation(() => new Promise(resolve => { resolveUpload = resolve }))
    const page = await mount('/files?project_id=1'); choose(page); await settle(); click(page, '上传'); await settle()
    const oldUploadSignal = mocks.api.uploadFile.mock.lastCall[1].signal; const oldListSignal = mocks.api.getFiles.mock.lastCall[2]
    await page.router.push('/files?project_id=2'); await settle(); expect(oldUploadSignal.aborted).toBe(true); expect(oldListSignal.aborted).toBe(true)
    resolveRows({ data: [entry('A-secret')], total: 1 }); resolveUpload({ data: entry('A-upload') }); await settle()
    expect(page.container.textContent).toContain('B.txt'); expect(page.container.textContent).not.toContain('A-secret'); expect(page.container.querySelector('[data-upload-file]').disabled).toBe(true)
  })
  it('canceling an upload prevents a late response from completing it', async () => {
    let resolveUpload; mocks.api.uploadFile.mockImplementation(() => new Promise(resolve => { resolveUpload = resolve }))
    const page = await mount(); choose(page); await settle(); click(page, '上传'); await settle()
    const options = mocks.api.uploadFile.mock.lastCall[1]; options.onUploadProgress({ loaded: 1, total: 2 }); await settle(); expect(page.container.textContent).toContain('50%')
    click(page, '取消上传'); expect(options.signal.aborted).toBe(true); resolveUpload({ data: entry('canceled') }); await settle()
    expect(mocks.api.getFiles).toHaveBeenCalledTimes(1)
  })
})
