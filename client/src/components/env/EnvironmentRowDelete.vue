<template>
  <button
    type="button"
    class="env-row-delete-toggle"
    :class="{ 'is-armed': armed }"
    :disabled="disabled"
    :aria-label="armed ? `确认${label}` : label"
    :aria-pressed="armed"
    :title="armed ? `确认${label}（4 秒内再次点击）` : label"
    @click.stop="handleClick"
  >
    <svg viewBox="0 0 18 18" fill="none" aria-hidden="true">
      <circle cx="9" cy="9" r="6.75" />
      <path :d="armed ? 'M6.5 6.5l5 5M11.5 6.5l-5 5' : 'M5.5 9h7'" />
    </svg>
  </button>
</template>

<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'

const props = defineProps({
  disabled: { type: Boolean, default: false },
  label: { type: String, default: '删除' }
})
const emit = defineEmits(['confirm'])
const armed = ref(false)
let deadline = 0
let timer = null

function reset() {
  if (timer !== null) clearTimeout(timer)
  timer = null
  deadline = 0
  armed.value = false
}

function handleClick() {
  if (props.disabled) return
  const now = Date.now()
  if (armed.value && now < deadline) {
    reset()
    emit('confirm')
    return
  }
  // A background tab may delay timers; the deadline still prevents a late
  // click from confirming an expired deletion.
  reset()
  armed.value = true
  deadline = now + 4000
  timer = setTimeout(reset, 4000)
}

watch(() => props.disabled, disabled => {
  if (disabled) reset()
})
onBeforeUnmount(reset)
</script>

<style scoped>
.env-row-delete-toggle {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 4px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--el-text-color-placeholder);
  cursor: pointer;
  transition: color .15s, background-color .15s;
}
.env-row-delete-toggle svg { width: 18px; height: 18px; stroke: currentColor; stroke-width: 1.5; stroke-linecap: round; stroke-linejoin: round; }
.env-row-delete-toggle:hover:not(:disabled) { color: var(--el-text-color-secondary); background: var(--el-fill-color-light); }
.env-row-delete-toggle.is-armed { color: var(--el-color-danger); }
.env-row-delete-toggle.is-armed:hover:not(:disabled) { color: var(--el-color-danger); background: var(--el-color-danger-light-9); }
.env-row-delete-toggle:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: 1px; }
.env-row-delete-toggle:disabled { cursor: not-allowed; opacity: .45; }
</style>
