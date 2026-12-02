// @vitest-environment jsdom
import { createApp, h, nextTick } from 'vue'
import ElementPlus from 'element-plus'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import AppearancePanel from './AppearancePanel.vue'
import { DEFAULT_APPEARANCE, STORAGE_KEY, applyAppearance, normalizeAppearance } from '../../utils/appearance'

const messages = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn() }))
vi.mock('element-plus', async importOriginal => ({ ...await importOriginal(), ElMessage: messages }))

let app, host, originalClass, originalStyle
const flush = async () => { await nextTick(); await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() }
const button = label => [...host.querySelectorAll('button')].find(element => element.textContent.trim() === label)
const preview = () => host.querySelector('.workspace-preview')
const rootState = () => ({ className: document.documentElement.className, style: document.documentElement.style.cssText })
const stored = () => JSON.parse(localStorage.getItem(STORAGE_KEY))
const field = key => host.querySelector(`#appearance-${key}`)

async function mount() {
  host = document.createElement('div')
  document.body.append(host)
  app = createApp({ render: () => h(AppearancePanel) })
  app.use(ElementPlus)
  app.mount(host)
  await flush()
}
function unmount() { app?.unmount(); host?.remove(); app = null; host = null }
async function click(label) { const target = button(label); expect(target, label).toBeTruthy(); target.click(); await flush() }
async function mode(value) { host.querySelector(`input[name="appearance-theme"][value="${value}"]`).click(); await flush() }
async function edit(key, value) {
  const input = field(key)
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await flush()
}
function seed(value) {
  const settings = normalizeAppearance(value)
  localStorage.setItem(STORAGE_KEY, JSON.stringify(settings))
  applyAppearance(settings)
  return settings
}

beforeEach(() => {
  originalClass = document.documentElement.className
  originalStyle = document.documentElement.style.cssText
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  const storage = new Map()
  vi.stubGlobal('localStorage', { getItem: key => storage.get(key) ?? null, setItem: (key, value) => storage.set(key, String(value)), clear: () => storage.clear() })
  seed(DEFAULT_APPEARANCE)
  messages.success.mockReset(); messages.error.mockReset()
})
afterEach(() => {
  unmount()
  document.body.innerHTML = ''
  document.documentElement.className = originalClass
  document.documentElement.style.cssText = originalStyle
  vi.restoreAllMocks()
  localStorage.clear()
  vi.unstubAllGlobals()
})

describe('appearance editor draft and saved settings', () => {
  it('loads saved per-mode colors and layout preferences with no pending changes or new writes', async () => {
    const saved = seed({ theme: 'dark', sidebarCollapsed: true, pageSize: 50,
      colors: { light: { primary: '#123456' }, dark: { primary: '#ABCDEF', text: '#FFFEEE' } } })
    const writes = vi.spyOn(localStorage, 'setItem')
    await mount()
    expect(host.querySelector('input[value="dark"]').checked).toBe(true)
    expect(field('primary').value).toBe('#ABCDEF')
    expect(field('text').value).toBe('#FFFEEE')
    expect(host.querySelector('[role="switch"]').getAttribute('aria-checked')).toBe('true')
    expect(host.textContent).toContain('50 条/页')
    expect(preview().dataset.theme).toBe('dark')
    expect(button('保存设置').disabled).toBe(true)
    expect(writes).not.toHaveBeenCalled()
    expect(stored()).toEqual(saved)
  })

  it('previews presets, custom text, and another mode locally until the user saves', async () => {
    const before = rootState(), saved = stored()
    await mount()
    const writes = vi.spyOn(localStorage, 'setItem')
    await click('鸢尾紫')
    expect(preview().style.getPropertyValue('--el-color-primary')).toBe('#7655C9')
    await edit('text', '#213456')
    expect(preview().style.getPropertyValue('--el-text-color-primary')).toBe('#213456')
    expect(host.textContent).toContain('自定义配色')
    await mode('dark')
    await click('松石青')
    expect(preview().dataset.theme).toBe('dark')
    expect(preview().style.getPropertyValue('--el-bg-color')).toBe('#141414')
    expect(preview().style.getPropertyValue('--el-color-primary')).toBe('#65CFCA')
    expect(rootState()).toEqual(before)
    expect(stored()).toEqual(saved)
    expect(writes).not.toHaveBeenCalled()
    expect(button('保存设置').disabled).toBe(false)
    expect(host.textContent).toContain('有未保存的修改')
  })

  it('saves both mode palettes, applies the chosen mode globally, and restores them when reopened', async () => {
    seed({ sidebarCollapsed: true, pageSize: 10 })
    await mount()
    await edit('primary', '#abc')
    await edit('text', '#234')
    await mode('dark')
    await edit('primary', '#C9AAFF')
    await edit('buttonText', '#123')
    await click('保存设置')
    const saved = stored()
    expect(saved.colors.light.primary).toBe('#AABBCC')
    expect(saved.colors.light.text).toBe('#223344')
    expect(saved.colors.dark.primary).toBe('#C9AAFF')
    expect(saved.colors.dark.buttonText).toBe('#112233')
    expect(saved).toMatchObject({ theme: 'dark', sidebarCollapsed: true, pageSize: 10 })
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(document.documentElement.style.getPropertyValue('--el-color-primary')).toBe('#C9AAFF')
    expect(document.documentElement.style.getPropertyValue('--app-primary-contrast')).toBe('#112233')
    expect(messages.success).toHaveBeenCalledOnce()
    expect(button('保存设置').disabled).toBe(true)
    unmount()
    const writes = vi.spyOn(localStorage, 'setItem')
    await mount()
    expect(field('primary').value).toBe('#C9AAFF')
    await mode('light')
    expect(field('primary').value).toBe('#AABBCC')
    expect(field('text').value).toBe('#223344')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(stored()).toEqual(saved)
    expect(writes).not.toHaveBeenCalled()
  })

  it('blocks saving invalid hex even if its mode is no longer visible, without changing global settings', async () => {
    await mount()
    const before = rootState(), saved = stored()
    const writes = vi.spyOn(localStorage, 'setItem')
    await edit('primary', '#ZZZZZZ')
    expect(field('primary').getAttribute('aria-invalid')).toBe('true')
    expect(host.querySelector('[role="alert"]').textContent).toContain('有效的十六进制颜色')
    expect(button('保存设置').disabled).toBe(true)
    await click('保存设置')
    await mode('dark')
    expect(button('保存设置').disabled).toBe(true)
    await click('保存设置')
    expect(rootState()).toEqual(before)
    expect(stored()).toEqual(saved)
    expect(writes).not.toHaveBeenCalled()
    expect(messages.success).not.toHaveBeenCalled()
    await mode('light')
    await edit('primary', '#075')
    expect(host.querySelector('[role="alert"]')).toBeNull()
    expect(button('保存设置').disabled).toBe(false)
  })

  it('resets only the draft and discards it back to the saved settings', async () => {
    const saved = seed({ theme: 'dark', pageSize: 50, colors: { dark: { primary: '#C9AAFF' } } })
    await mount()
    const before = rootState(), writes = vi.spyOn(localStorage, 'setItem')
    await click('恢复默认')
    expect(preview().dataset.theme).toBe('light')
    expect(field('primary').value).toBe(DEFAULT_APPEARANCE.colors.light.primary)
    expect(button('保存设置').disabled).toBe(false)
    expect(rootState()).toEqual(before)
    expect(stored()).toEqual(saved)
    await click('撤销修改')
    expect(preview().dataset.theme).toBe('dark')
    expect(field('primary').value).toBe('#C9AAFF')
    expect(host.textContent).toContain('50 条/页')
    expect(button('保存设置').disabled).toBe(true)
    expect(button('撤销修改').disabled).toBe(true)
    expect(rootState()).toEqual(before)
    expect(writes).not.toHaveBeenCalled()
  })

  it('retains the unsaved draft and current global theme on storage failure, then permits retry', async () => {
    await mount()
    const before = rootState(), saved = stored()
    await mode('dark')
    await click('琥珀橙')
    const writes = vi.spyOn(localStorage, 'setItem').mockImplementation(() => { throw new Error('Quota exceeded') })
    await click('保存设置')
    expect(messages.error).toHaveBeenCalledOnce()
    expect(messages.success).not.toHaveBeenCalled()
    expect(stored()).toEqual(saved)
    expect(rootState()).toEqual(before)
    expect(field('primary').value).toBe('#F3AD71')
    expect(button('保存设置').disabled).toBe(false)
    writes.mockRestore()
    await click('保存设置')
    expect(stored().colors.dark.primary).toBe('#F3AD71')
    expect(document.documentElement.classList.contains('dark')).toBe(true)
    expect(button('保存设置').disabled).toBe(true)
  })

  it('switches all five sample modules without navigating or changing saved appearance', async () => {
    await mount()
    const before = rootState(), saved = stored(), location = window.location.href
    const push = vi.spyOn(window.history, 'pushState'), replace = vi.spyOn(window.history, 'replaceState')
    for (const [label, sample] of [['需求', '登录流程体验优化'], ['接口', '获取用户信息'], ['自动化', '登录与订单场景'], ['用例', '登录成功验证'], ['Bug', '登录状态显示异常']]) {
      await click(label)
      expect(button(label).getAttribute('aria-pressed')).toBe('true')
      expect(preview().querySelector('h5').textContent).toBe(label + '管理')
      expect(preview().textContent).toContain(sample)
    }
    expect(window.location.href).toBe(location)
    expect(push).not.toHaveBeenCalled()
    expect(replace).not.toHaveBeenCalled()
    expect(rootState()).toEqual(before)
    expect(stored()).toEqual(saved)
    expect(button('保存设置').disabled).toBe(true)
  })

  it('accepts the native color input and can match readable button text within the preview', async () => {
    await mount()
    const before = rootState()
    const picker = host.querySelector('input[type="color"][aria-label="选择主题色"]')
    picker.value = '#ffffaa'
    picker.dispatchEvent(new Event('input', { bubbles: true }))
    await flush()
    expect(field('primary').value).toBe('#FFFFAA')
    expect(host.textContent).toContain('按钮文字对比度偏低')
    await click('自动匹配')
    expect(field('buttonText').value).toBe('#101828')
    expect(preview().style.getPropertyValue('--app-primary-contrast')).toBe('#101828')
    // Mid-gray needs pure black: neither white nor the preset dark navy reaches 4.5:1.
    await edit('primary', '#777777')
    await click('自动匹配')
    expect(field('buttonText').value).toBe('#000000')
    expect(host.textContent).toContain('按钮与文字清晰可读')
    expect(rootState()).toEqual(before)
  })
})
