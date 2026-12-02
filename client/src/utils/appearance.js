export const STORAGE_KEY = 'atp_appearance_settings'

const freeze = value => {
  Object.values(value).forEach(item => { if (item && typeof item === 'object') freeze(item) })
  return Object.freeze(value)
}

export const DEFAULT_APPEARANCE = freeze({
  theme: 'light',
  sidebarCollapsed: false,
  pageSize: 20,
  colors: {
    light: { primary: '#3563E9', buttonText: '#FFFFFF', text: '#1F2329', secondaryText: '#646A73' },
    dark: { primary: '#89A7FF', buttonText: '#101828', text: '#E5EAF3', secondaryText: '#A3ADBD' },
  },
})

const preset = (id, name, description, light, dark) => ({
  id, name, description,
  colors: {
    light: { ...DEFAULT_APPEARANCE.colors.light, primary: light },
    dark: { ...DEFAULT_APPEARANCE.colors.dark, primary: dark },
  },
})

export const APPEARANCE_PRESETS = freeze([
  preset('blue', '经典蓝', '清晰、专注的工作界面', '#3563E9', '#89A7FF'),
  preset('purple', '鸢尾紫', '柔和而鲜明的重点色', '#7655C9', '#B5A0F5'),
  preset('teal', '松石青', '沉稳、舒适的视觉感受', '#087F80', '#65CFCA'),
  preset('amber', '琥珀橙', '温暖、醒目的操作提示', '#B65315', '#F3AD71'),
])

const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value)

export function normalizeHex(value) {
  if (typeof value !== 'string' || !/^#(?:[\da-f]{3}|[\da-f]{6})$/i.test(value.trim())) return null
  const hex = value.trim().slice(1).toUpperCase()
  return '#' + (hex.length === 3 ? [...hex].map(part => part + part).join('') : hex)
}

export const isHexColor = value => normalizeHex(value) !== null

export function normalizeAppearance(input) {
  const value = isObject(input) ? input : {}
  const colors = {}
  for (const mode of ['light', 'dark']) {
    const source = isObject(value.colors?.[mode]) ? value.colors[mode] : {}
    colors[mode] = Object.fromEntries(Object.entries(DEFAULT_APPEARANCE.colors[mode])
      .map(([key, fallback]) => [key, normalizeHex(source[key]) || fallback]))
  }
  return {
    theme: value.theme === 'dark' ? 'dark' : 'light',
    sidebarCollapsed: typeof value.sidebarCollapsed === 'boolean' ? value.sidebarCollapsed : false,
    pageSize: [10, 20, 50].includes(value.pageSize) ? value.pageSize : 20,
    colors,
  }
}

export function readAppearance(storage) {
  try {
    const saved = (storage === undefined ? globalThis.localStorage : storage)?.getItem(STORAGE_KEY)
    return normalizeAppearance(saved ? JSON.parse(saved) : null)
  } catch {
    // Storage can be blocked or contain an older/corrupt value. Never erase it on read.
    return normalizeAppearance(null)
  }
}

export function saveAppearance(value, storage) {
  const target = storage === undefined ? globalThis.localStorage : storage
  if (!target?.setItem) throw new Error('浏览器存储不可用，无法保存外观设置')
  const previous = readAppearance(target)
  const next = isObject(value) ? value : {}
  // Older callers still save only the original three settings. Keep both palettes.
  const merged = { ...previous, ...next, colors: {} }
  for (const mode of ['light', 'dark']) {
    merged.colors[mode] = { ...previous.colors[mode], ...(isObject(next.colors?.[mode]) ? next.colors[mode] : {}) }
  }
  const normalized = normalizeAppearance(merged)
  target.setItem(STORAGE_KEY, JSON.stringify(normalized))
  return normalized
}

const rgb = hex => normalizeHex(hex).slice(1).match(/.{2}/g).map(part => Number.parseInt(part, 16))
const toHex = values => '#' + values.map(value => Math.round(value).toString(16).padStart(2, '0')).join('').toUpperCase()
const mix = (color, target, weight) => toHex(rgb(color).map((value, index) => value * (1 - weight) + rgb(target)[index] * weight))
const luminance = color => rgb(color).map(value => {
  const channel = value / 255
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
}).reduce((sum, channel, index) => sum + channel * [0.2126, 0.7152, 0.0722][index], 0)

export function contrastRatio(first, second) {
  if (!isHexColor(first) || !isHexColor(second)) return 0
  const a = luminance(first), b = luminance(second)
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

const contrastEndpoint = background => contrastRatio('#000000', background) > contrastRatio('#FFFFFF', background) ? '#000000' : '#FFFFFF'
const readableColor = (color, background) => {
  if (contrastRatio(color, background) >= 4.5) return color
  const endpoint = contrastEndpoint(background)
  let low = 0, high = 1
  // Find the smallest tonal adjustment; use the passing side after rounding to RGB.
  for (let i = 0; i < 14; i++) {
    const middle = (low + high) / 2
    if (contrastRatio(mix(color, endpoint, middle), background) >= 4.5) high = middle
    else low = middle
  }
  return mix(color, endpoint, high)
}

const SURFACES = {
  light: {
    'bg-color': '#FFFFFF', 'bg-color-page': '#F2F3F5', 'bg-color-overlay': '#FFFFFF',
    'border-color': '#DCDFE6', 'border-color-light': '#E4E7ED', 'border-color-lighter': '#EBEEF5',
    'border-color-extra-light': '#F2F6FC', 'border-color-dark': '#D4D7DE', 'border-color-darker': '#CDD0D6',
    'fill-color': '#F0F2F5', 'fill-color-light': '#F5F7FA', 'fill-color-lighter': '#FAFAFA',
    'fill-color-extra-light': '#FAFCFF', 'fill-color-dark': '#EBEDF0', 'fill-color-darker': '#E6E8EB', 'fill-color-blank': '#FFFFFF',
    'mask-color': 'rgba(255, 255, 255, 0.9)', 'mask-color-extra-light': 'rgba(255, 255, 255, 0.3)',
  },
  dark: {
    'bg-color': '#141414', 'bg-color-page': '#0A0A0A', 'bg-color-overlay': '#1D1E1F',
    'border-color': '#4C4D4F', 'border-color-light': '#414243', 'border-color-lighter': '#363637',
    'border-color-extra-light': '#2B2B2C', 'border-color-dark': '#58585B', 'border-color-darker': '#636466',
    'fill-color': '#303030', 'fill-color-light': '#262727', 'fill-color-lighter': '#1D1D1D',
    'fill-color-extra-light': '#191919', 'fill-color-dark': '#39393A', 'fill-color-darker': '#424243', 'fill-color-blank': '#141414',
    'mask-color': 'rgba(0, 0, 0, 0.8)', 'mask-color-extra-light': 'rgba(0, 0, 0, 0.3)',
  },
}

export function appearanceVariables(settings) {
  const normalized = normalizeAppearance(settings)
  const { theme } = normalized
  const colors = normalized.colors[theme]
  const surface = SURFACES[theme]
  const background = surface['bg-color']
  const buttonEndpoint = contrastEndpoint(colors.buttonText)
  const accentSurfaces = [background, surface['bg-color-overlay'], surface['fill-color-light'], mix(colors.primary, background, 0.9)]
  const accentBackground = accentSurfaces.sort((a, b) => theme === 'dark' ? luminance(b) - luminance(a) : luminance(a) - luminance(b))[0]
  const variables = {
    ...Object.fromEntries(Object.entries(surface).map(([key, value]) => ['--el-' + key, value])),
    'color-scheme': theme,
    '--el-color-primary': colors.primary,
    '--el-color-primary-rgb': rgb(colors.primary).join(', '),
    '--el-color-primary-dark-2': mix(colors.primary, theme === 'dark' ? '#FFFFFF' : '#000000', 0.2),
    '--el-text-color-primary': colors.text,
    '--el-text-color-regular': colors.text,
    '--el-text-color-secondary': colors.secondaryText,
    '--el-text-color-placeholder': mix(colors.secondaryText, background, 0.25),
    '--el-text-color-disabled': mix(colors.secondaryText, background, 0.5),
    '--app-primary-contrast': colors.buttonText,
    '--app-primary-hover': readableColor(mix(colors.primary, buttonEndpoint, 0.12), colors.buttonText),
    '--app-primary-active': readableColor(mix(colors.primary, buttonEndpoint, 0.24), colors.buttonText),
    '--app-accent-text': readableColor(colors.primary, accentBackground),
  }
  for (let step = 1; step <= 9; step++) variables[`--el-color-primary-light-${step}`] = mix(colors.primary, background, step / 10)
  return variables
}

export function applyAppearance(settings, root = globalThis.document?.documentElement) {
  const normalized = normalizeAppearance(settings)
  if (root) {
    root.classList.toggle('dark', normalized.theme === 'dark')
    for (const [property, value] of Object.entries(appearanceVariables(normalized))) root.style.setProperty(property, value)
  }
  return normalized
}
