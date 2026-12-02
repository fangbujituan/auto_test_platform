<template>
  <div class="appearance-panel">
    <header class="appearance-heading">
      <div><h3>外观设置</h3><p>为所有工作台选择一套熟悉、清晰的配色。</p></div>
      <el-button :icon="RefreshLeft" @click="resetDefaults">恢复默认</el-button>
    </header>

    <div class="appearance-layout">
      <div class="appearance-controls">
        <section class="settings-card" aria-labelledby="theme-mode-heading">
          <div class="section-heading"><h4 id="theme-mode-heading">主题模式</h4><span>浅色与深色分别保存配色</span></div>
          <div class="mode-options">
            <label v-for="mode in modes" :key="mode.value" class="mode-option" :class="{ selected: appearanceForm.theme === mode.value }">
              <input v-model="appearanceForm.theme" type="radio" name="appearance-theme" :value="mode.value" :aria-label="mode.label" />
              <el-icon><component :is="mode.icon" /></el-icon>
              <span><strong>{{ mode.label }}</strong><small>{{ mode.hint }}</small></span>
              <el-icon v-if="appearanceForm.theme === mode.value" class="selected-check"><CircleCheckFilled /></el-icon>
            </label>
          </div>
        </section>

        <section class="settings-card" aria-labelledby="color-settings-heading">
          <div class="section-heading"><h4 id="color-settings-heading">界面配色</h4><span>{{ appearanceForm.theme === 'dark' ? '深色模式' : '浅色模式' }}</span></div>
          <div class="palette-options" aria-label="预设配色">
            <button v-for="preset in APPEARANCE_PRESETS" :key="preset.id" type="button" class="palette-option" :class="{ selected: selectedPreset === preset.id }" :aria-pressed="selectedPreset === preset.id" :title="preset.description" @click="selectPreset(preset)">
              <span class="palette-swatch" :style="{ background: preset.colors[appearanceForm.theme].primary, color: preset.colors[appearanceForm.theme].buttonText }"><el-icon v-if="selectedPreset === preset.id"><Check /></el-icon></span>
              {{ preset.name }}
            </button>
          </div>
          <div class="custom-heading"><span>自定义颜色</span><span v-if="!selectedPreset" class="custom-label">自定义配色</span></div>
          <div v-for="field in colorFields" :key="field.key" class="color-setting">
            <label :for="`appearance-${field.key}`"><strong>{{ field.label }}</strong><small>{{ field.hint }}</small></label>
            <div class="color-controls">
              <button v-if="field.key === 'buttonText'" type="button" class="auto-contrast" @click="matchButtonText">自动匹配</button>
              <div class="color-input" :class="{ invalid: !isHexColor(activeColors[field.key]) }">
                <input type="color" :value="normalizeHex(activeColors[field.key]) || DEFAULT_APPEARANCE.colors[appearanceForm.theme][field.key]" :aria-label="`选择${field.label}`" @input="activeColors[field.key] = $event.target.value.toUpperCase()" />
                <input :id="`appearance-${field.key}`" v-model="activeColors[field.key]" type="text" spellcheck="false" maxlength="7" :aria-invalid="!isHexColor(activeColors[field.key])" :aria-describedby="!isHexColor(activeColors[field.key]) ? 'appearance-color-error' : undefined" />
              </div>
            </div>
          </div>
          <p v-if="hasInvalidColors" id="appearance-color-error" class="color-error" role="alert">{{ invalidColorModes.join('、') }}中有无效颜色，请输入有效的十六进制颜色，例如 #3563E9 或 #369。</p>
          <p v-else-if="lowContrast.length" class="contrast-notice"><el-icon><Warning /></el-icon>{{ lowContrast.join('、') }}对比度偏低，建议调整颜色以便阅读。</p>
          <p v-else class="contrast-notice contrast-pass"><el-icon><CircleCheck /></el-icon>按钮与文字清晰可读</p>
        </section>

        <section class="settings-card preferences-card" aria-labelledby="layout-heading">
          <div class="section-heading"><h4 id="layout-heading">布局偏好</h4></div>
          <div class="preference-row"><label for="appearance-sidebar">侧边栏默认折叠</label><el-switch id="appearance-sidebar" v-model="appearanceForm.sidebarCollapsed" aria-label="侧边栏默认折叠" /></div>
          <div class="preference-row"><label>每页默认显示条数</label><el-select v-model="appearanceForm.pageSize" aria-label="每页默认显示条数"><el-option v-for="size in [10, 20, 50]" :key="size" :value="size" :label="`${size} 条/页`" /></el-select></div>
        </section>
      </div>

      <aside class="appearance-preview-column" aria-label="配色效果预览">
        <div class="preview-heading"><h4>效果预览</h4><span class="preview-live"><i />实时预览</span></div>
        <div class="workspace-preview" :style="previewVariables" :data-theme="appearanceForm.theme">
          <div class="preview-brand"><span class="brand-icon"><el-icon><Monitor /></el-icon></span><strong>ATP 工作台</strong><span class="preview-caption">配色示例</span></div>
          <div class="preview-modules" aria-label="预览模块">
            <button v-for="module in modules" :key="module.id" type="button" :class="{ active: previewModule === module.id }" :aria-pressed="previewModule === module.id" @click="previewModule = module.id">{{ module.label }}</button>
          </div>
          <div class="preview-body">
            <div class="preview-title"><div><h5>{{ activeModule.label }}管理</h5><p>所有模块使用统一的界面配色</p></div><el-button type="primary" size="small" :icon="Plus">新建</el-button></div>
            <div class="preview-filters"><span class="preview-filter active">全部记录 <b>12</b></span><span class="preview-filter">我负责的</span></div>
            <div class="preview-record selected"><span class="preview-checkbox"><el-icon><Check /></el-icon></span><div><strong>{{ activeModule.sample }}</strong><small>刚刚更新 · 我负责的</small></div><span class="preview-link">查看详情</span></div>
            <div class="preview-record"><span class="preview-checkbox empty" /><div><strong>数据一致性校验</strong><small>昨天更新 · 团队共享</small></div><span class="preview-success"><i />已完成</span></div>
            <div class="preview-buttons"><el-button type="primary" size="small">主要操作</el-button><el-button size="small">次要操作</el-button><el-button type="primary" size="small" disabled>不可用</el-button></div>
            <div class="preview-typography"><strong>正文标题与内容</strong><p>辅助说明帮助你了解当前状态。</p><span class="preview-link">链接与选中状态</span></div>
          </div>
        </div>
        <div class="preview-scope"><el-icon><Connection /></el-icon><p>统一应用于需求、接口、自动化、用例和 Bug 管理。状态、优先级和请求方法保留各自的标识颜色。</p></div>
      </aside>
    </div>

    <footer class="appearance-actions">
      <div><span v-if="dirty" class="unsaved-state"><i />有未保存的修改</span><span v-else>当前设置已生效</span><small>调整仅在预览中展示，保存后应用到所有模块。</small></div>
      <div class="action-buttons"><el-button :disabled="!dirty" @click="discardChanges">撤销修改</el-button><el-button type="primary" :disabled="!dirty || hasInvalidColors" @click="handleSave">保存设置</el-button></div>
    </footer>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Sunny, Moon, Check, Plus, Monitor, RefreshLeft, CircleCheckFilled, CircleCheck, Warning, Connection } from '@element-plus/icons-vue'
import { DEFAULT_APPEARANCE, APPEARANCE_PRESETS, readAppearance, saveAppearance, normalizeAppearance,
  appearanceVariables, applyAppearance, isHexColor, normalizeHex, contrastRatio } from '../../utils/appearance'

const appearanceForm = reactive(readAppearance())
const baseline = ref(JSON.stringify(appearanceForm))
const modes = [{ value: 'light', label: '浅色模式', hint: '明亮清晰，适合日间使用', icon: Sunny }, { value: 'dark', label: '深色模式', hint: '降低亮度，适合暗光环境', icon: Moon }]
const colorFields = [
  { key: 'primary', label: '主题色', hint: '主要按钮背景、选中状态和强调色' },
  { key: 'buttonText', label: '按钮文字', hint: '主要按钮上的文字与图标' },
  { key: 'text', label: '正文颜色', hint: '页面标题、内容和表单文字' },
  { key: 'secondaryText', label: '辅助文字', hint: '说明、更新时间等次要信息' },
]
const modules = [{ id: 'requirement', label: '需求', sample: '登录流程体验优化' }, { id: 'api', label: '接口', sample: '获取用户信息' },
  { id: 'automation', label: '自动化', sample: '登录与订单场景' }, { id: 'case', label: '用例', sample: '登录成功验证' }, { id: 'bug', label: 'Bug', sample: '登录状态显示异常' }]
const previewModule = ref('requirement')
const activeModule = computed(() => modules.find(module => module.id === previewModule.value))
const activeColors = computed(() => appearanceForm.colors[appearanceForm.theme])
const previewVariables = computed(() => appearanceVariables(appearanceForm))
const dirty = computed(() => JSON.stringify(appearanceForm) !== baseline.value)
const invalidColorModes = computed(() => modes.filter(mode => Object.values(appearanceForm.colors[mode.value]).some(color => !isHexColor(color))).map(mode => mode.label))
const hasInvalidColors = computed(() => invalidColorModes.value.length > 0)
const selectedPreset = computed(() => APPEARANCE_PRESETS.find(preset => colorFields.every(field =>
  normalizeHex(activeColors.value[field.key]) === preset.colors[appearanceForm.theme][field.key]))?.id)
const lowContrast = computed(() => {
  const { primary, buttonText, text, secondaryText } = activeColors.value
  const background = previewVariables.value['--el-bg-color']
  return [[buttonText, primary, '按钮文字'], [text, background, '正文'], [secondaryText, background, '辅助文字']]
    .filter(([foreground, back]) => contrastRatio(foreground, back) < 4.5).map(([, , label]) => label)
})
const selectPreset = preset => { appearanceForm.colors[appearanceForm.theme] = { ...preset.colors[appearanceForm.theme] } }
const matchButtonText = () => {
  const primary = activeColors.value.primary
  if (!isHexColor(primary)) return
  const darkText = contrastRatio('#101828', primary) >= 4.5 ? '#101828' : '#000000'
  activeColors.value.buttonText = contrastRatio('#FFFFFF', primary) >= contrastRatio(darkText, primary) ? '#FFFFFF' : darkText
}
const resetDefaults = () => { Object.assign(appearanceForm, normalizeAppearance(DEFAULT_APPEARANCE)) }
const discardChanges = () => {
  Object.assign(appearanceForm, readAppearance())
  baseline.value = JSON.stringify(appearanceForm)
}
const handleSave = () => {
  if (hasInvalidColors.value) return
  try {
    const saved = saveAppearance(appearanceForm)
    applyAppearance(saved)
    Object.assign(appearanceForm, saved)
    baseline.value = JSON.stringify(saved)
    ElMessage.success('外观设置已保存，所有模块已统一配色')
  } catch {
    ElMessage.error('保存失败，请检查浏览器是否允许本地存储后重试')
  }
}
</script>

<style scoped>
.appearance-panel { max-width: 1140px; margin: 0 auto; padding: 8px 12px 0; color: var(--el-text-color-primary); }
.appearance-heading { display:flex; align-items:center; justify-content:space-between; gap:20px; margin-bottom:28px; }
h3 { font-size:23px; font-weight:600; margin:0 0 9px; letter-spacing:-.3px; }
.appearance-heading p { margin:0; font-size:13px; color:var(--el-text-color-secondary); line-height:1.7; }
.appearance-layout { display:grid; grid-template-columns:minmax(340px,1.15fr) minmax(330px,1fr); gap:28px; align-items:start; }
.appearance-controls { display:flex; flex-direction:column; gap:18px; }
.settings-card { padding:22px; border:1px solid var(--el-border-color-lighter); border-radius:12px; background:var(--el-bg-color); }
.section-heading { display:flex; align-items:center; justify-content:space-between; gap:12px; margin-bottom:18px; }
h4 { font-size:14px; font-weight:600; margin:0; }
.section-heading>span { font-size:11px; color:var(--el-text-color-secondary); }
.mode-options { display:grid; grid-template-columns:1fr 1fr; gap:12px; }
.mode-option { position:relative; display:flex; align-items:center; gap:10px; padding:16px 12px; border:1px solid var(--el-border-color-light); border-radius:8px; cursor:pointer; }
.mode-option.selected { border-color:var(--el-color-primary); background:var(--el-color-primary-light-9); }
.mode-option>input { position:absolute; inset:0; width:100%; height:100%; margin:0; opacity:0; cursor:pointer; }
.mode-option:has(input:focus-visible) { outline:2px solid var(--el-color-primary); outline-offset:3px; }
.mode-option>.el-icon { font-size:19px; color:var(--el-text-color-secondary); flex-shrink:0; }
.mode-option.selected>.el-icon { color:var(--app-accent-text); }
.mode-option strong,.mode-option small { display:block; }
.mode-option strong { font-size:13px; font-weight:500; }
.mode-option small { margin-top:6px; color:var(--el-text-color-secondary); font-size:10px; line-height:1.5; }
.mode-option>.selected-check { font-size:15px; position:absolute; top:7px; right:7px; }
.palette-options { display:grid; grid-template-columns:repeat(4,1fr); gap:10px; }
.palette-option { display:flex; flex-direction:column; align-items:center; gap:9px; padding:12px 5px; border:1px solid var(--el-border-color-lighter); border-radius:8px; background:var(--el-bg-color); color:var(--el-text-color-regular); cursor:pointer; font:inherit; font-size:12px; }
.palette-option:hover { background:var(--el-fill-color-light); }
.palette-option.selected { border-color:var(--el-color-primary); color:var(--app-accent-text); background:var(--el-color-primary-light-9); }
.palette-swatch { display:grid; place-items:center; width:28px; height:28px; border-radius:50%; font-size:17px; }
.custom-heading { display:flex; align-items:center; justify-content:space-between; color:var(--el-text-color-secondary); font-size:11px; margin-top:24px; margin-bottom:8px; }
.custom-label { color:var(--app-accent-text); }
.color-setting { display:flex; align-items:center; justify-content:space-between; gap:12px; padding:13px 0; }
.color-setting label { min-width:0; }
.color-setting label strong { display:block; font-size:13px; font-weight:500; }
.color-setting label small { display:block; font-size:11px; color:var(--el-text-color-secondary); margin-top:6px; line-height:1.5; }
.color-controls { display:flex; align-items:center; gap:8px; flex-shrink:0; }
.color-input { display:flex; align-items:center; gap:7px; border:1px solid var(--el-border-color); border-radius:7px; padding:4px 8px 4px 5px; background:var(--el-fill-color-blank); }
.color-input:focus-within { border-color:var(--el-color-primary); box-shadow:0 0 0 1px var(--el-color-primary); }
.color-input.invalid { border-color:var(--el-color-danger); }
.color-input input[type=color] { width:25px; height:25px; padding:0; border:0; background:transparent; cursor:pointer; }
.color-input input[type=color]::-webkit-color-swatch-wrapper { padding:1px; }
.color-input input[type=color]::-webkit-color-swatch { border:1px solid var(--el-border-color-light); border-radius:4px; }
.color-input input[type=text] { width:73px; border:0; padding:0; outline:none; background:transparent; color:var(--el-text-color-regular); font:12px ui-monospace,SFMono-Regular,Consolas,monospace; }
.auto-contrast { padding:0; border:0; background:none; font:inherit; font-size:11px; color:var(--app-accent-text); cursor:pointer; }
.color-error,.contrast-notice { margin:10px 0 0; font-size:11px; line-height:1.7; color:var(--el-color-danger); }
.contrast-notice { display:flex; align-items:flex-start; gap:5px; color:var(--el-color-warning); }
.contrast-notice .el-icon { flex-shrink:0; margin-top:3px; }
.contrast-pass { color:var(--el-text-color-secondary); }
.preference-row { display:flex; align-items:center; justify-content:space-between; gap:16px; font-size:13px; }
.preference-row+.preference-row { margin-top:16px; }
.preference-row .el-select { width:130px; }
.appearance-preview-column { position:sticky; top:0; }
.preview-heading { display:flex; align-items:center; justify-content:space-between; margin:0 0 16px; }
.preview-live { display:flex; align-items:center; gap:6px; font-size:11px; color:var(--el-text-color-secondary); }
.preview-live i { width:5px; height:5px; background:var(--el-color-success); border-radius:50%; }
.workspace-preview { color:var(--el-text-color-primary); background:var(--el-bg-color); border:1px solid var(--el-border-color-light); border-radius:12px; overflow:hidden; box-shadow:0 8px 28px rgb(0 0 0 / 4%); }
.preview-brand { display:flex; align-items:center; gap:8px; padding:18px 16px; font-size:12px; border-bottom:1px solid var(--el-border-color-lighter); }
.brand-icon { color:var(--app-accent-text); font-size:18px; display:flex; }
.preview-caption { margin-left:auto; color:var(--el-text-color-secondary); font-size:10px; }
.preview-modules { display:flex; gap:2px; padding:10px; background:var(--el-fill-color-light); }
.preview-modules button { flex:1; padding:8px 2px; border:0; border-radius:5px; background:transparent; color:var(--el-text-color-secondary); font:inherit; font-size:11px; cursor:pointer; }
.preview-modules button.active { color:var(--app-accent-text); background:var(--el-color-primary-light-9); font-weight:500; }
.preview-body { padding:20px 16px; }
.preview-title { display:flex; align-items:center; justify-content:space-between; gap:10px; }
.preview-title h5 { font-size:16px; margin:0 0 7px; font-weight:600; }
.preview-title p { font-size:10px; color:var(--el-text-color-secondary); margin:0; }
.preview-filters { display:flex; gap:14px; padding:20px 0 9px; border-bottom:1px solid var(--el-border-color-lighter); }
.preview-filter { font-size:11px; color:var(--el-text-color-secondary); }
.preview-filter.active { color:var(--app-accent-text); }
.preview-filter b { font-size:9px; padding:1px 4px; border-radius:3px; background:var(--el-color-primary-light-9); font-weight:400; }
.preview-record { display:flex; align-items:center; gap:8px; padding:14px 9px; margin:8px -4px; border-radius:6px; }
.preview-record.selected { background:var(--el-color-primary-light-9); }
.preview-checkbox { flex-shrink:0; display:grid; place-items:center; width:13px; height:13px; border-radius:3px; border:1px solid var(--el-color-primary); background:var(--el-color-primary); color:var(--app-primary-contrast); font-size:10px; }
.preview-checkbox.empty { border-color:var(--el-border-color); background:transparent; }
.preview-record>div { min-width:0; flex:1; }
.preview-record strong { display:block; font-size:11px; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.preview-record small { display:block; font-size:9px; color:var(--el-text-color-secondary); margin-top:7px; }
.preview-link { font-size:10px; color:var(--app-accent-text); white-space:nowrap; }
.preview-success { display:flex; align-items:center; gap:3px; font-size:9px; color:var(--el-color-success); white-space:nowrap; }
.preview-success i { width:4px; height:4px; border-radius:50%; background:currentColor; }
.preview-buttons { display:flex; gap:7px; border-top:1px solid var(--el-border-color-lighter); padding-top:16px; margin-top:16px; }
.preview-buttons .el-button+.el-button { margin-left:0; }
.preview-typography { margin-top:24px; padding:15px; background:var(--el-fill-color-light); border-radius:6px; }
.preview-typography strong { font-size:12px; font-weight:500; }
.preview-typography p { font-size:11px; color:var(--el-text-color-secondary); margin:8px 0 10px; }
.preview-scope { display:flex; gap:8px; margin:16px 4px; color:var(--el-text-color-secondary); }
.preview-scope>.el-icon { flex-shrink:0; margin-top:3px; font-size:13px; }
.preview-scope p { font-size:11px; line-height:1.8; margin:0; }
.appearance-actions { display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:16px; margin-top:24px; padding:20px 0 8px; border-top:1px solid var(--el-border-color-lighter); }
.appearance-actions>div>span { display:flex; align-items:center; gap:6px; font-size:12px; color:var(--el-text-color-secondary); }
.appearance-actions small { display:block; margin-top:7px; font-size:11px; color:var(--el-text-color-secondary); }
.unsaved-state i { width:5px; height:5px; background:var(--el-color-warning); border-radius:50%; }
.action-buttons { display:flex; gap:10px; }
.action-buttons .el-button+.el-button { margin-left:0; }
.palette-option:focus-visible,.auto-contrast:focus-visible,.preview-modules button:focus-visible { outline:2px solid var(--el-color-primary); outline-offset:3px; }
@media(max-width:1100px) { .appearance-layout { grid-template-columns:minmax(0,1fr); } .appearance-preview-column { position:static; max-width:560px; } .color-setting label small { max-width:none; } }
@media(max-width:600px) { .appearance-panel { padding:0; } .appearance-heading { align-items:flex-start; } h3 { font-size:20px; } .settings-card { padding:16px; } .mode-options { grid-template-columns:1fr; } .color-setting { flex-wrap:wrap; } .color-setting label { min-width:150px; } .color-controls { margin-left:auto; } .section-heading>span { font-size:10px; } .appearance-actions { align-items:flex-start; } .appearance-actions .action-buttons { width:100%; justify-content:flex-end; } }
</style>
