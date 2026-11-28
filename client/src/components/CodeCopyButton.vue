<template>
  <button
    type="button"
    class="code-copy-button"
    :aria-label="label"
    :title="label"
    :disabled="disabled"
    @click="$emit('click', $event)"
  >
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="8" y="3" width="13" height="14" rx="2.5" />
      <path d="M16 21H5.5A2.5 2.5 0 0 1 3 18.5V9a2.5 2.5 0 0 1 2.5-2.5" />
    </svg>
  </button>
</template>

<script setup>
defineProps({
  label: { type: String, default: '复制代码' },
  disabled: { type: Boolean, default: false }
})
defineEmits(['click'])
</script>

<style scoped>
.code-copy-button {
  position: absolute;
  top: 10px;
  right: 10px;
  z-index: 2;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 5px;
  border: 0;
  border-radius: 5px;
  background: #fff;
  color: #52565e;
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}
.code-copy-button svg { width: 20px; height: 20px; flex-shrink: 0; }
.code-copy-button:hover:not(:disabled) { background: #f1f3f5; color: #24292f; }
.code-copy-button:active:not(:disabled) { background: #e8ebef; }
.code-copy-button:focus-visible { outline: 2px solid var(--el-color-primary, #409eff); outline-offset: 1px; }
.code-copy-button:disabled { opacity: .4; cursor: default; }
</style>
