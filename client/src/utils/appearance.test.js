import { describe, expect, it, vi } from 'vitest'
import {
  APPEARANCE_PRESETS, DEFAULT_APPEARANCE, STORAGE_KEY, applyAppearance, appearanceVariables,
  contrastRatio, isHexColor, normalizeAppearance, normalizeHex, readAppearance, saveAppearance,
} from './appearance'

const storageWith = value => {
  let saved = value === undefined ? null : JSON.stringify(value)
  return { getItem: vi.fn(() => saved), setItem: vi.fn((_key, next) => { saved = next }), removeItem: vi.fn() }
}

describe('appearance settings persistence', () => {
  it('upgrades existing theme preferences without losing the original settings', () => {
    const storage = storageWith({ theme: 'dark', sidebarCollapsed: true, pageSize: 50 })
    const result = readAppearance(storage)
    expect(result).toEqual({ ...DEFAULT_APPEARANCE, theme: 'dark', sidebarCollapsed: true, pageSize: 50 })
    expect(storage.setItem).not.toHaveBeenCalled()
    expect(storage.removeItem).not.toHaveBeenCalled()
  })

  it('normalizes each invalid field independently and never shares mutable defaults', () => {
    const value = normalizeAppearance({ theme: 'system', sidebarCollapsed: 'true', pageSize: 500,
      colors: { light: { primary: ' #0aF ', text: 'var(--secret)', buttonText: '#12', secondaryText: '#666666' } } })
    expect(value).toEqual({ ...DEFAULT_APPEARANCE, colors: {
      light: { ...DEFAULT_APPEARANCE.colors.light, primary: '#00AAFF', secondaryText: '#666666' },
      dark: DEFAULT_APPEARANCE.colors.dark,
    } })
    value.colors.dark.primary = '#000000'
    expect(normalizeAppearance(null).colors.dark.primary).toBe('#89A7FF')
  })

  it.each(['{"broken":', 'null', '[]', '"unexpected"'])('safely reads malformed or unsupported JSON %s', text => {
    const storage = { getItem: () => text, removeItem: vi.fn() }
    expect(readAppearance(storage)).toEqual(DEFAULT_APPEARANCE)
    expect(storage.removeItem).not.toHaveBeenCalled()
  })

  it('falls back on blocked storage reads without writing or erasing preferences', () => {
    const storage = { getItem: () => { throw new Error('Blocked') }, setItem: vi.fn(), removeItem: vi.fn() }
    expect(readAppearance(storage)).toEqual(DEFAULT_APPEARANCE)
    expect(storage.setItem).not.toHaveBeenCalled()
    expect(storage.removeItem).not.toHaveBeenCalled()
  })

  it('retains both custom palettes when older callers save only the original preferences', () => {
    const storage = storageWith()
    const custom = normalizeAppearance({ colors: {
      light: { primary: '#075', text: '#123' }, dark: { primary: '#FBA', buttonText: '#222' },
    } })
    saveAppearance(custom, storage)
    const saved = saveAppearance({ theme: 'dark', sidebarCollapsed: true, pageSize: 10 }, storage)
    expect(saved.colors).toEqual(custom.colors)
    expect(readAppearance(storage)).toEqual(saved)
    expect(storage.setItem).toHaveBeenLastCalledWith(STORAGE_KEY, JSON.stringify(saved))
  })

  it('merges a partial palette edit without dropping its other colors or the other mode', () => {
    const storage = storageWith({ theme: 'dark', colors: { dark: { primary: '#ABCDEF' }, light: { text: '#123456' } } })
    const result = saveAppearance({ colors: { light: { primary: '#456' } } }, storage)
    expect(result.theme).toBe('dark')
    expect(result.colors.light.primary).toBe('#445566')
    expect(result.colors.light.text).toBe('#123456')
    expect(result.colors.dark.primary).toBe('#ABCDEF')
  })

  it('surfaces storage write errors and never applies the theme while saving', () => {
    const error = new Error('Quota exceeded')
    const storage = { getItem: () => null, setItem: () => { throw error } }
    expect(() => saveAppearance({ theme: 'dark' }, storage)).toThrow(error)
    expect(() => saveAppearance({}, null)).toThrow('浏览器存储不可用')
  })
})

describe('appearance palette generation', () => {
  it.each(['red', '#1234', '#12345678', '#12', '#GGGGGG', 'rgb(1,2,3)', '', null, 123])('rejects non-opaque or invalid hex %j', value => {
    expect(normalizeHex(value)).toBeNull()
    expect(isHexColor(value)).toBe(false)
  })

  it('uses standard relative-luminance contrast and accepts normalized short hex', () => {
    expect(normalizeHex(' #abc ')).toBe('#AABBCC')
    expect(contrastRatio('#fff', '#000')).toBe(21)
    expect(contrastRatio('#3563e9', '#3563E9')).toBe(1)
    expect(contrastRatio('invalid', '#fff')).toBe(0)
  })

  it.each(APPEARANCE_PRESETS.flatMap(preset => ['light', 'dark'].map(theme => ({ preset, theme }))))(
    '$preset.name / $theme has readable default button and body colors', ({ preset, theme }) => {
      const colors = preset.colors[theme]
      const variables = appearanceVariables({ theme, colors: preset.colors })
      expect(contrastRatio(colors.primary, colors.buttonText)).toBeGreaterThanOrEqual(4.5)
      expect(contrastRatio(colors.text, variables['--el-bg-color'])).toBeGreaterThanOrEqual(4.5)
      expect(contrastRatio(colors.secondaryText, variables['--el-bg-color'])).toBeGreaterThanOrEqual(4.5)
    },
  )

  it.each(['#FFFFFF', '#000000', '#FFFF00', '#777777', '#FF00FF', '#00FFFF'])(
    'keeps custom %s links and filled button states readable in either mode', primary => {
      for (const theme of ['light', 'dark']) {
        for (const buttonText of ['#FFFFFF', '#000000', '#777777']) {
          const variables = appearanceVariables({ theme, colors: { [theme]: { primary, buttonText } } })
          expect(variables['--el-color-primary']).toBe(primary)
          expect(variables['--app-primary-contrast']).toBe(buttonText)
          for (const background of ['--el-bg-color', '--el-bg-color-overlay', '--el-fill-color-light', '--el-color-primary-light-9']) {
            expect(contrastRatio(variables['--app-accent-text'], variables[background])).toBeGreaterThanOrEqual(4.5)
          }
          expect(contrastRatio(variables['--app-primary-hover'], buttonText)).toBeGreaterThanOrEqual(4.5)
          expect(contrastRatio(variables['--app-primary-active'], buttonText)).toBeGreaterThanOrEqual(4.5)
        }
      }
    },
  )

  it('generates complete mode palettes while leaving semantic status colors alone', () => {
    const variables = appearanceVariables({ theme: 'dark', colors: { dark: { primary: '#123456', text: '#ABCDEF' } } })
    expect(variables['--el-color-primary-rgb']).toBe('18, 52, 86')
    expect(variables['--el-text-color-regular']).toBe('#ABCDEF')
    expect(variables['--el-bg-color']).toBe('#141414')
    expect(variables['--el-fill-color-blank']).toBe('#141414')
    for (let step = 1; step <= 9; step++) expect(isHexColor(variables[`--el-color-primary-light-${step}`])).toBe(true)
    expect(Object.keys(variables).some(name => /--el-color-(?:success|danger|warning)/.test(name))).toBe(false)
  })

  it('overwrites every dark/custom token on switching to light instead of leaving stale values', () => {
    const root = { classList: { toggle: vi.fn() }, style: { setProperty: vi.fn() } }
    const current = new Map()
    root.style.setProperty.mockImplementation((name, value) => current.set(name, value))
    applyAppearance({ theme: 'dark', colors: { dark: { primary: '#AAFFAA' } } }, root)
    expect(current.get('--el-color-primary')).toBe('#AAFFAA')
    applyAppearance(DEFAULT_APPEARANCE, root)
    expect(root.classList.toggle).toHaveBeenLastCalledWith('dark', false)
    expect(Object.fromEntries(current)).toEqual(appearanceVariables(DEFAULT_APPEARANCE))
    expect(current.get('color-scheme')).toBe('light')
    expect(current.get('--el-bg-color')).toBe('#FFFFFF')
  })
})
