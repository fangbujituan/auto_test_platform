<template>
  <el-popover v-model:visible="visible" trigger="click" placement="bottom-start" :fallback-placements="['top-start', 'bottom-start']" :popper-options="popperOptions" :width="440" :disabled="disabled" popper-class="automation-add-step-popover" :show-arrow="false">
    <template #reference>
      <span class="add-step-trigger add-step-popover"><slot><el-button :disabled="disabled" :icon="Plus">添加步骤</el-button></slot></span>
    </template>
    <div class="step-picker" aria-label="选择步骤类型">
      <section v-for="group in AUTOMATION_STEP_GROUPS" :key="group.label" class="step-group">
        <h4>{{ group.label }}</h4>
        <div class="step-options">
          <button v-for="item in group.items" :key="item.kind" type="button" class="step-option" :data-step-kind="item.kind" :disabled="disabled" @click="choose(item.kind)">
            <span class="step-icon" :class="`kind-${item.kind}`"><el-icon><component :is="icons[item.icon]" /></el-icon></span>
            <span class="option-copy"><strong>{{ item.label }}</strong><small>{{ item.hint }}</small></span>
          </button>
        </div>
      </section>
    </div>
  </el-popover>
</template>
<script setup>
import { ref, watch } from 'vue'
import { Plus, Connection, DocumentChecked, Position, Link, FolderOpened, Share, Refresh, RefreshRight, Document, Coin, Timer, Download } from '@element-plus/icons-vue'
import { AUTOMATION_STEP_GROUPS } from '../../utils/automationStepForm'
const props = defineProps({ disabled: Boolean })
const emit = defineEmits(['select'])
const visible = ref(false)
const popperOptions = { modifiers: [{ name: 'flip', options: { padding: 12 } }, { name: 'preventOverflow', options: { padding: 12, altAxis: true, tether: false } }] }
const icons = { Connection, DocumentChecked, Position, Link, FolderOpened, Share, Refresh, RefreshRight, Document, Coin, Timer, Download }
watch(() => props.disabled, value => { if (value) visible.value = false })
function choose(kind) { if (!props.disabled) { visible.value = false; emit('select', kind) } }
</script>
<style scoped>
.add-step-trigger { display: flex; width: 100%; }
.add-step-trigger > :deep(button) { width: 100%; }
.step-picker { color: var(--el-text-color-primary); max-height: min(65vh, calc(100dvh - 64px)); overflow-y: auto; overscroll-behavior: contain; }
.step-group + .step-group { margin-top: 14px; padding-top: 10px; border-top: 1px solid var(--el-border-color-lighter); }
h4 { margin: 2px 6px 8px; font-size: 11px; font-weight: 500; color: var(--el-text-color-secondary); }
.step-options { display: grid; grid-template-columns: 1fr 1fr; gap: 4px; }
.step-option { display: flex; align-items: center; min-width: 0; gap: 9px; padding: 10px 7px; border: 0; border-radius: 7px; text-align: left; background: transparent; cursor: pointer; color: inherit; }
.step-option:hover, .step-option:focus-visible { background: var(--el-color-primary-light-9); }
.step-option:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: -2px; }
.step-icon { flex-shrink: 0; display: grid; place-items: center; width: 29px; height: 29px; border-radius: 7px; color: var(--app-accent-text, var(--el-color-primary)); background: var(--el-color-primary-light-9); font-size: 17px; }
.kind-api, .kind-case, .kind-http, .kind-curl { color: #569be8; background: color-mix(in srgb, #569be8 10%, var(--el-bg-color)); }
.kind-script, .kind-database, .kind-wait { color: #ce9550; background: color-mix(in srgb, #ce9550 10%, var(--el-bg-color)); }
.option-copy { display: flex; flex-direction: column; min-width: 0; gap: 5px; }
.option-copy strong { font-size: 12px; font-weight: 500; white-space: nowrap; }
.option-copy small { color: var(--el-text-color-secondary); font-size: 10px; line-height: 1.4; }
</style>
<style>
.automation-add-step-popover.el-popover { max-width: calc(100vw - 24px); padding: 16px; border-radius: 12px; box-sizing: border-box; }
@media (max-width: 480px) { .automation-add-step-popover .step-options { grid-template-columns: 1fr; } }
</style>
