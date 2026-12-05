<template>
  <el-tooltip
    placement="top"
    effect="light"
    :trigger="['hover', 'focus']"
    :show-after="150"
    :hide-after="80"
    popper-class="env-help-tooltip"
  >
    <template #content><slot name="content">{{ content }}</slot></template>
    <button type="button" class="env-help-trigger" :aria-label="label">
      <svg viewBox="0 0 20 20" fill="none" aria-hidden="true">
        <circle cx="10" cy="10" r="7.25" />
        <path d="M7.9 7.6a2.15 2.15 0 0 1 4.2.7c0 1.5-2.1 1.7-2.1 3.1" />
        <circle cx="10" cy="14" r=".7" fill="currentColor" stroke="none" />
      </svg>
    </button>
  </el-tooltip>
</template>

<script setup>
defineProps({
  label: { type: String, required: true },
  content: { type: String, default: '' }
})
</script>

<style scoped>
.env-help-trigger {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 24px;
  width: 24px;
  height: 24px;
  padding: 3px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--el-text-color-placeholder);
  cursor: help;
  transition: color .15s, background-color .15s;
}
.env-help-trigger svg { width: 18px; height: 18px; stroke: currentColor; stroke-width: 1.4; stroke-linecap: round; }
.env-help-trigger:hover, .env-help-trigger:focus-visible { color: var(--el-color-primary); background: var(--el-color-primary-light-9); }
.env-help-trigger:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 1px; }
</style>

<style>
.el-popper.env-help-tooltip {
  max-width: min(320px, calc(100vw - 32px));
  padding: 10px 12px;
  border-radius: 8px;
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.75;
  overflow-wrap: anywhere;
  box-shadow: 0 4px 16px #00000014;
}
</style>
